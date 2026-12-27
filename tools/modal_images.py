#!/usr/bin/env python3
"""Modal fallback for the episode images (Qwen-Image 2.1 on a Modal GPU, workspace creatyoasis).

Used when the first Kaggle account did not deliver every image. It is built to protect Modal credits:
  - only the shots that have no image yet are generated, identical prompts are generated once
  - ONE request renders several images back-to-back on ONE warm GPU container (batch endpoint, key "prompts")
  - requests go one after the other (never in parallel: parallel calls spin up extra billed containers)
  - no characters are registered or stored on the Modal app
  - if the endpoint is down or too slow the script stops at once so the next provider (FLUX via Cloudflare / HF) takes over

usage: modal_images.py shots.json outdir
env  : MODAL_BATCH_URL / MODAL_SINGLE_URL (optional), MODAL_STEPS (default 40), MODAL_BATCH_SIZE (default 4),
       MODAL_TOKEN_ID / MODAL_TOKEN_SECRET (optional; sent as Modal-Key / Modal-Secret headers when set, for proxy-auth endpoints)
Writes outdir/NN.jpg for every shot it could draw; prints how many images exist at the end. Exit code is always 0."""
import base64
import hashlib
import io
import json
import math
import os
import re
import sys
import time

import requests
from PIL import Image

BATCH_URL = os.environ.get("MODAL_BATCH_URL") or "https://creatyoasis--qwen-image-2-1-generate-images.modal.run"
SINGLE_URL = os.environ.get("MODAL_SINGLE_URL") or "https://creatyoasis--qwen-image-2-1-generate-image.modal.run"
STEPS = int(os.environ.get("MODAL_STEPS", "40"))
BATCH = max(1, int(os.environ.get("MODAL_BATCH_SIZE", "4")))
TIMEOUT = int(os.environ.get("MODAL_TIMEOUT", "420"))      # total seconds allowed for one request (cold start + 4 images ~ 160 s)
STYLE = ", hand-drawn 2D explainer cartoon illustration, wide shot showing the whole scene with every character fully visible, stick-figure characters with a big round white head and a thick uneven black outline, muted earthy palette of beige, olive, dusty maroon and slate blue, a fully painted background place with a few props, soft shading, subtle paper texture, no text"
NATIVE = [(1328, 1328), (1664, 928), (928, 1664), (1472, 1104), (1104, 1472), (1584, 1056), (1056, 1584)]
MAGIC = (b"\x89PNG", b"\xff\xd8\xff", b"RIFF", b"GIF8")


class Down(RuntimeError):
    """endpoint down / too slow on every attempt: stop asking Modal"""


def native(w, h):
    t = math.log(w / h)
    return min(NATIVE, key=lambda s: abs(math.log(s[0] / s[1]) - t))


def is_img(b):
    return b[:4] in MAGIC or b[:2] == b"\xff\xd8"


def walk(o):
    """every image hidden anywhere in a JSON answer: base64 strings (optionally data: URLs) or image URLs"""
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "error" and isinstance(v, str):
                raise ValueError("endpoint error: " + v[:300])
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)
    elif isinstance(o, str):
        s = o.strip()
        if s.startswith("http") and re.search(r"\.(png|jpe?g|webp)(\?|$)", s, re.I):
            r = requests.get(s, timeout=120)
            r.raise_for_status()
            yield r.content
        elif len(s) > 200:
            s = s.split(",", 1)[1] if s.startswith("data:") and "," in s else s
            try:
                b = base64.b64decode(s, validate=False)
                if is_img(b):
                    yield b
            except Exception:
                pass


def extract(resp):
    if resp.headers.get("content-type", "").startswith("image/") or is_img(resp.content[:8]):
        return [resp.content]
    try:
        data = resp.json()
    except Exception:
        raise ValueError("unrecognised answer: " + resp.text[:200])
    imgs = list(walk(data))
    if not imgs:
        raise ValueError("no image in answer: " + str(data)[:300])
    return imgs


def headers():
    h = {}
    if os.environ.get("MODAL_TOKEN_ID") and os.environ.get("MODAL_TOKEN_SECRET"):
        h["Modal-Key"], h["Modal-Secret"] = os.environ["MODAL_TOKEN_ID"], os.environ["MODAL_TOKEN_SECRET"]
    return h


def post(url, body, tries=2):
    """POST with a hard total limit. Modal answers '303 see other' about every 150 s and requests follows it with a fresh
    read timeout, so a request stuck in Modal's queue would never end by itself: the hook enforces the total limit."""
    last, dead = None, False
    for a in range(tries):
        deadline = time.monotonic() + TIMEOUT

        def hook(resp, *args, **kw):
            if time.monotonic() > deadline:
                raise requests.exceptions.Timeout("no result after %ds" % TIMEOUT)
            return resp
        try:
            t0 = time.time()
            r = requests.post(url, json=body, headers=headers(), timeout=(15, 170), hooks={"response": hook})
            r.raise_for_status()
            imgs = extract(r)
            print("  modal answered in %ds: %d image(s), content-type %s, %d bytes" % (time.time() - t0, len(imgs), r.headers.get("content-type", "?")[:30], len(r.content)), flush=True)
            return imgs
        except Exception as e:  # noqa
            last = e
            resp = getattr(e, "response", None)
            dead = isinstance(e, (requests.exceptions.Timeout, requests.exceptions.ConnectionError)) or (resp is not None and resp.status_code >= 500)
            print("  modal attempt %d failed: %s" % (a + 1, str(e)[:200]), flush=True)
            if resp is not None and resp.status_code in (401, 403):
                raise Down("modal refuses the call (%d)" % resp.status_code)
            time.sleep(5 * (a + 1))
    if dead:
        raise Down(str(last)[:200])
    raise RuntimeError(str(last)[:200])


def save(b, path, w, h):
    """cover-fit the picture to the shot's w x h and store it as jpg"""
    try:
        im = Image.open(io.BytesIO(b))
        im.load()
        im = im.convert("RGB")
        k = max(w / im.size[0], h / im.size[1])
        im = im.resize((max(w, round(im.size[0] * k)), max(h, round(im.size[1] * k))), Image.LANCZOS)
        x, y = (im.size[0] - w) // 2, (im.size[1] - h) // 2
        im.crop((x, y, x + w, y + h)).save(path, "JPEG", quality=92)
        return os.path.getsize(path) > 5000
    except Exception as e:  # noqa
        print("  could not read an image from modal:", repr(e)[:120], flush=True)
        return False


def main():
    shots = json.load(open(sys.argv[1]))
    out = sys.argv[2]
    os.makedirs(out, exist_ok=True)
    style = next((s.get("style") for s in shots if s.get("style")), None)      # same style words the Kaggle kernel appends
    todo, have = [], 0
    for s in shots:
        n = int(s["n"])
        path = os.path.join(out, "%02d.jpg" % n)
        if os.path.exists(path) and os.path.getsize(path) > 5000:
            have += 1
            continue
        p = str(s.get("p0") or s.get("p") or s.get("prompt") or "")      # p0 = the prompt before real-item reference wording
        w, h = int(s.get("w") or 720), int(s.get("h") or 1280)
        sty = style if style is not None else ("" if "stick" in p.lower() else STYLE)
        todo.append({"n": n, "path": path, "w": w, "h": h, "prompt": p + sty})
    if not todo:
        print("modal: nothing to draw (%d of %d already there)" % (have, len(shots)))
        return
    print("modal: %d image(s) to draw, %d already there" % (len(todo), have), flush=True)
    groups = {}
    for t in todo:                                      # one request has ONE size: group by the nearest native size
        groups.setdefault(native(t["w"], t["h"]), []).append(t)
    done, t0 = 0, time.time()
    bad_in_row = 0
    try:
        for (nw, nh), grp in groups.items():
            uniq = {}
            for t in grp:                               # identical prompts are generated once
                uniq.setdefault(hashlib.sha1(t["prompt"].encode()).hexdigest(), []).append(t)
            keys = list(uniq)
            for i in range(0, len(keys), BATCH):
                chunk = keys[i:i + BATCH]
                prompts = [uniq[k][0]["prompt"] for k in chunk]
                print("modal batch %d-%d of %d (%dx%d)" % (i + 1, i + len(chunk), len(keys), nw, nh), flush=True)
                body = {"steps": STEPS, "width": nw, "height": nh, "prompts": prompts}
                try:
                    imgs = post(BATCH_URL, body)
                except Down:
                    raise
                except Exception as e:  # noqa
                    print("  batch failed:", str(e)[:200], flush=True)
                    imgs = []
                got = {}
                for k, b in zip(chunk, imgs):
                    if save(b, uniq[k][0]["path"], uniq[k][0]["w"], uniq[k][0]["h"]):
                        got[k] = uniq[k][0]["path"]
                missing = [k for k in chunk if k not in got]
                if missing and imgs:
                    print("  batch returned %d of %d: drawing the rest one by one" % (len(got), len(chunk)), flush=True)
                for k in missing[:BATCH]:                  # single calls only reuse the now-warm container
                    try:
                        one = post(SINGLE_URL, {"steps": STEPS, "width": nw, "height": nh, "prompt": uniq[k][0]["prompt"]}, tries=1)
                        if save(one[0], uniq[k][0]["path"], uniq[k][0]["w"], uniq[k][0]["h"]):
                            got[k] = uniq[k][0]["path"]
                    except Down:
                        raise
                    except Exception as e:  # noqa
                        print("  single call failed:", str(e)[:160], flush=True)
                for k, first in got.items():
                    for t in uniq[k][1:]:               # same prompt used by more than one shot
                        try:
                            import shutil
                            shutil.copy(first, t["path"])
                        except Exception:
                            pass
                    done += len(uniq[k])
                bad_in_row = 0 if got else bad_in_row + 1
                if bad_in_row >= 2:
                    print("modal gave nothing twice in a row, stopping", flush=True)
                    raise Down("two empty batches")
    except Down as e:
        print("modal stopped:", e, flush=True)
    total = sum(1 for s in shots if os.path.exists(os.path.join(out, "%02d.jpg" % int(s["n"]))) and os.path.getsize(os.path.join(out, "%02d.jpg" % int(s["n"]))) > 5000)
    print("modal images: %d drawn now, %d of %d shots have an image (%ds)" % (done, total, len(shots), time.time() - t0))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa
        print("modal step failed:", repr(e)[:300])
