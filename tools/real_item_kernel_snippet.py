# Helper block that tools/patch_kernel.py injects into the pulled Kaggle notebook
# (simoncreaty/episode-images-qwen) when a shot carries `ref_b64` (the item cutout
# made by tools/real_item.py). Nothing here is pasted by hand any more.
#
# Contract: every function NEVER raises and returns None / falls back to the normal,
# item-free render, so a failure here can only cost the item reference, never the shot.
# The cutout is the only (= last) reference image: the notebook has no character
# reference at all, it renders from text only.
import base64, json, os, subprocess, urllib.request, uuid

REAL_DIR = "/tmp/real_refs"   # NOT /kaggle/working: the workflow collects every *.jpg there


def real_item_ref(shot):
    """Path of the real-item reference (cutout on light gray) for this shot, or None."""
    b64 = shot.get("ref_b64")
    if not b64:
        return None
    try:
        os.makedirs(REAL_DIR, exist_ok=True)
        path = os.path.join(REAL_DIR, "item_%s.%s" % (shot["n"], shot.get("ref_ext", "jpg")))
        with open(path, "wb") as f:
            f.write(base64.b64decode(b64))
        return path
    except Exception as e:
        print("real item ref failed for shot", shot.get("n"), repr(e)[:120], flush=True)
        return None


def real_http_edit(port, shot, prompt, w, h):
    """Render with the item as reference image via sd-server /v1/images/edits.
    Returns image bytes, or None on any problem (caller then renders normally)."""
    path = real_item_ref(shot)
    if not path:
        return None
    try:
        bd = "----real" + uuid.uuid4().hex
        parts = []
        for k, v in (("prompt", prompt), ("n", "1"), ("size", "%dx%d" % (w, h)),
                     ("response_format", "b64_json")):
            parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (bd, k, v)).encode())
        with open(path, "rb") as f:
            img = f.read()
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"image[]\"; filename=\"%s\"\r\n"
                      "Content-Type: image/jpeg\r\n\r\n" % (bd, os.path.basename(path))).encode() + img + b"\r\n")
        parts.append(("--%s--\r\n" % bd).encode())
        req = urllib.request.Request("http://127.0.0.1:%d/v1/images/edits" % port, data=b"".join(parts),
                                     headers={"Content-Type": "multipart/form-data; boundary=" + bd})
        resp = json.loads(urllib.request.urlopen(req, timeout=400).read())
        return base64.b64decode(resp["data"][0]["b64_json"])
    except Exception as e:
        print("real item edit failed for shot", shot.get("n"), repr(e)[:160], flush=True)
        return None


def real_cli_run(cmd, env, shot, out_path):
    """sd-cli with the item as `-r` reference; on failure/no file re-run without it
    and with the original prompt `p0`. Returns the CompletedProcess of the last run."""
    path = real_item_ref(shot)
    if path:
        try:
            r = subprocess.run(list(cmd) + ["-r", path], env=env, capture_output=True, text=True)
            if r.returncode == 0 and os.path.exists(out_path):
                return r
            print("real item cli render failed for shot", shot.get("n"), "- retry without item", flush=True)
        except Exception as e:
            print("real item cli error", shot.get("n"), repr(e)[:120], flush=True)
        p0 = shot.get("p0")
        if p0:
            cmd = [c.replace(shot["p"], p0) if isinstance(c, str) and shot["p"] in c else c for c in cmd]
    return subprocess.run(cmd, env=env, capture_output=True, text=True)
