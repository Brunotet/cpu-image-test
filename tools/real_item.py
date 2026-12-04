#!/usr/bin/env python3
"""Real-item support for the episode image pipeline.

A shot may carry `real_url` (direct URL of a real photo, public domain / CC) and
`credit` ({source, author, license, page} or a plain string).

Two sub-commands, both used by .github/workflows/episode.yml:

  prepare    BEFORE the Kaggle kernel runs.
             download photo -> rembg (U2Net) -> transparent cutout.
             Writes <work>/shots_final.json (shots + `ref_b64` for the kernel and
             an adjusted prompt), <work>/cut_<n>.png and <work>/manifest.json.
             Any failure for a shot leaves that shot exactly as it was.

  composite  AFTER the kernel ran.
             pastes the UNTOUCHED cutout over the generated image of that shot
             (in place, in the kernel output dir), copies cut_<n>.png and writes
             credits.json into episodes/<EP>/.
             Any failure for a shot leaves the generated image as it was.

Nothing here raises to the caller: the worst case is "normal image, no real item".
"""
import argparse
import base64
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import sys
from urllib.parse import urlparse, urljoin

from PIL import Image

UA = "episode-image-bot/1.0 (GitHub Actions; CC/PD photo fetch)"
MAX_BYTES = 15 * 1024 * 1024
MAX_SIDE = 2000          # cutout is stored at most this large
REF_SIDE = 512           # reference sent to the kernel
MIN_COVER, MAX_COVER = 0.02, 0.97   # sanity range for the alpha coverage

# placement rule (fractions of the generated frame)
ITEM_H = 0.40
ITEM_MAX_W = 0.45
CENTER_X = 0.72
BOTTOM_Y = 0.94

PROMPT_SUFFIX = (
    " The character stands left of centre and presents the object shown in the last"
    " reference image, which is placed at the lower right of the frame, fully visible,"
    " about 40 percent of the image height, keeping its real shape, colours and details."
)


def log(*a):
    print("[real_item]", *a, flush=True)


# --------------------------------------------------------------------------- download
def _host_is_public(host):
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified):
            return False
    return bool(infos)


def download(url, timeout=30, max_hops=5):
    """Fetch an image over http(s). Refuses non-public hosts, big files, non-images."""
    import requests
    cur = url
    for _ in range(max_hops + 1):
        p = urlparse(cur)
        if p.scheme not in ("http", "https") or not p.hostname:
            raise ValueError("bad url scheme/host")
        if not _host_is_public(p.hostname):
            raise ValueError("host is not public")
        r = requests.get(cur, headers={"User-Agent": UA}, timeout=timeout,
                         stream=True, allow_redirects=False)
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            cur = urljoin(cur, r.headers["Location"])
            r.close()
            continue
        r.raise_for_status()
        ctype = r.headers.get("Content-Type", "").lower()
        if ctype and not ctype.startswith("image/") and "octet-stream" not in ctype:
            raise ValueError("not an image: " + ctype)
        buf = bytearray()
        for chunk in r.iter_content(65536):
            buf += chunk
            if len(buf) > MAX_BYTES:
                raise ValueError("file too large")
        return bytes(buf)
    raise ValueError("too many redirects")


def open_image(data):
    im = Image.open(io.BytesIO(data))
    im.load()
    if im.width * im.height > 60_000_000:
        raise ValueError("image too many pixels")
    return im.convert("RGBA")


# --------------------------------------------------------------------------- cutout
_session = None


def rembg_remove(im):
    """Default remover: rembg with U2Net. Imported lazily (only needed in `prepare`)."""
    global _session
    from rembg import new_session, remove
    if _session is None:
        _session = new_session("u2net")
    return remove(im, session=_session)


def clean_cutout(out):
    """Remove the leftovers of the old background: faint haze in the mask, small detached blobs, a soft fringe at the edge and
    the old background's colour on the edge pixels. Never raises: returns the input when something is unavailable."""
    try:
        import numpy as np
        from PIL import ImageFilter
        arr = np.array(out.convert("RGBA")).astype("float32")
        a = arr[..., 3] / 255.0
        a = np.clip((a - 0.30) / 0.50, 0.0, 1.0)                       # haze below 30% disappears, above 80% is solid
        try:
            from scipy import ndimage as ndi
            lab, n = ndi.label(a > 0.5)
            if n > 1:
                sizes = ndi.sum(np.ones_like(a), lab, index=range(1, n + 1))
                keep = [i + 1 for i, v in enumerate(sizes) if v >= 0.05 * max(sizes)]
                keepmask = np.isin(lab, keep)
                keepmask = ndi.binary_dilation(keepmask, iterations=4)
                a = a * keepmask
            core = ndi.binary_erosion(a > 0.5, iterations=2)          # pull the edge in by 2 px: that is where the old background hides
            a = a * ndi.binary_dilation(core, iterations=1)
        except Exception:
            pass
        am = Image.fromarray((a * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(1.1))
        a = np.array(am).astype("float32") / 255.0
        rgb = arr[..., :3]
        w = (a > 0.98).astype("float32")                               # solid interior pixels give the true colour
        k = max(3, int(min(out.size) * 0.01) | 1)
        def blur(x):
            return np.array(Image.fromarray(x.astype("uint8")).filter(ImageFilter.GaussianBlur(k)))
        num = np.stack([blur(rgb[..., c] * w) for c in range(3)], axis=-1).astype("float32")
        den = blur(w * 255).astype("float32")[..., None] / 255.0
        fill = np.where(den > 0.02, num / np.maximum(den, 0.02), rgb)
        edge = (a < 0.98)[..., None]
        rgb = np.where(edge, np.clip(fill, 0, 255), rgb)
        res = np.dstack([rgb, a * 255]).astype("uint8")
        return Image.fromarray(res, "RGBA")
    except Exception as e:  # noqa: BLE001
        log("clean_cutout skipped:", e)
        return out


def make_cutout(im, remover=rembg_remove):
    """RGBA photo -> RGBA cutout cropped to the object. Raises if it looks wrong."""
    im = im.convert("RGBA")
    if max(im.size) > MAX_SIDE:
        s = MAX_SIDE / max(im.size)
        im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
    out = clean_cutout(remover(im).convert("RGBA"))
    alpha = out.getchannel("A")
    bbox = alpha.point(lambda v: 255 if v > 8 else 0).getbbox()
    if not bbox:
        raise ValueError("empty cutout")
    cover = sum(1 for v in alpha.getdata() if v > 8) / float(alpha.width * alpha.height)
    if not (MIN_COVER <= cover <= MAX_COVER):
        raise ValueError("implausible cutout coverage %.3f" % cover)
    out = out.crop(bbox)
    if out.width < 16 or out.height < 16:
        raise ValueError("cutout too small")
    return out


def reference_jpeg_b64(cut):
    """Cutout flattened on a plain light gray, small JPEG, for the Qwen reference."""
    c = cut.copy()
    if max(c.size) > REF_SIDE:
        s = REF_SIDE / max(c.size)
        c = c.resize((max(1, round(c.width * s)), max(1, round(c.height * s))), Image.LANCZOS)
    bg = Image.new("RGBA", c.size, (232, 232, 232, 255))
    bg.alpha_composite(c)
    buf = io.BytesIO()
    bg.convert("RGB").save(buf, "JPEG", quality=92)
    return base64.b64encode(buf.getvalue()).decode()


# --------------------------------------------------------------------------- compositing
def placement_box(W, H, cw, ch):
    """Rule: lower-right, ~40% of frame height, width capped, fully inside the frame."""
    h = ITEM_H * H
    w = cw * h / ch
    if w > ITEM_MAX_W * W:
        w = ITEM_MAX_W * W
        h = ch * w / cw
    w, h = max(1, round(w)), max(1, round(h))
    x = round(CENTER_X * W - w / 2)
    y = round(BOTTOM_Y * H - h)
    x = min(max(0, x), W - w)
    y = min(max(0, y), H - h)
    return x, y, w, h


def detect_box(gen, cut):
    """Optional: where did the model draw the item? SIFT matching + RANSAC homography.
    Returns (x, y, w, h) in frame pixels, or None. Needs opencv; never raises."""
    try:
        import cv2
        import numpy as np
        g = cv2.cvtColor(np.array(gen.convert("RGB")), cv2.COLOR_RGB2GRAY)
        bg = Image.new("RGBA", cut.size, (255, 255, 255, 255))
        bg.alpha_composite(cut)
        c = cv2.cvtColor(np.array(bg.convert("RGB")), cv2.COLOR_RGB2GRAY)
        mask = np.array(cut.getchannel("A").point(lambda v: 255 if v > 128 else 0))
        sift = cv2.SIFT_create()
        k1, d1 = sift.detectAndCompute(c, mask)
        k2, d2 = sift.detectAndCompute(g, None)
        if d1 is None or d2 is None or len(k1) < 8 or len(k2) < 8:
            return None
        m = cv2.BFMatcher().knnMatch(d1, d2, k=2)
        good = [a for a, b in (x for x in m if len(x) == 2) if a.distance < 0.7 * b.distance]
        if len(good) < 12:
            return None
        src = np.float32([k1[a.queryIdx].pt for a in good]).reshape(-1, 1, 2)
        dst = np.float32([k2[a.trainIdx].pt for a in good]).reshape(-1, 1, 2)
        Hm, inl = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
        if Hm is None or int(inl.sum()) < 12:
            return None
        w0, h0 = cut.size
        corners = np.float32([[0, 0], [w0, 0], [w0, h0], [0, h0]]).reshape(-1, 1, 2)
        q = cv2.perspectiveTransform(corners, Hm).reshape(-1, 2)
        x0, y0 = q.min(axis=0)
        x1, y1 = q.max(axis=0)
        w, h = x1 - x0, y1 - y0
        if w < 0.05 * gen.width or h < 0.05 * gen.height or w > gen.width or h > gen.height:
            return None
        # keep the cutout's own aspect ratio, centred on the detected spot
        s = h / cut.height
        nw, nh = round(cut.width * s), round(h)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        x = min(max(0, round(cx - nw / 2)), gen.width - nw)
        y = min(max(0, round(cy - nh / 2)), gen.height - nh)
        if nw < 1 or nh < 1 or nw > gen.width or nh > gen.height:
            return None
        return x, y, nw, nh
    except Exception as e:  # noqa: BLE001
        log("detect failed:", e)
        return None


def paste_cutout(gen, cut, detect=False):
    """Return (RGB image, (x, y, w, h)). The cutout pixels are only resized, never edited."""
    W, H = gen.size
    box = detect_box(gen, cut) if detect else None
    if box is None:
        box = placement_box(W, H, cut.width, cut.height)
    x, y, w, h = box
    item = cut if (w, h) == cut.size else cut.resize((w, h), Image.LANCZOS)
    base = gen.convert("RGBA")
    base.alpha_composite(item, (x, y))
    return base.convert("RGB"), box


def find_generated(kout, n):
    """Locate the kernel's image for shot n (01.jpg / 1.jpg / 001.jpg ...)."""
    best = None
    for root, _, files in os.walk(kout):
        for f in files:
            m = re.fullmatch(r"(\d+)\.jpe?g", f, re.I)
            if m and int(m.group(1)) == int(n):
                best = os.path.join(root, f)
    return best


# --------------------------------------------------------------------------- credits
def norm_credit(c, url):
    if isinstance(c, str):
        c = {"source": c}
    c = c if isinstance(c, dict) else {}
    return {
        "source": c.get("source", ""),
        "author": c.get("author", ""),
        "license": c.get("license", ""),
        "page": c.get("page", "") or c.get("url", ""),
        "image_url": url,
    }


# --------------------------------------------------------------------------- commands
def cmd_prepare(shots_path, work, remover=rembg_remove, fetch=download):
    os.makedirs(work, exist_ok=True)
    shots = json.load(open(shots_path))
    manifest = {}
    for s in shots:
        url = s.get("real_url")
        if not url:
            continue
        n = s.get("n")
        try:
            cut = make_cutout(open_image(fetch(url)), remover)
            cut_path = os.path.join(work, "cut_%s.png" % n)
            cut.save(cut_path)
            s["ref_b64"] = reference_jpeg_b64(cut)
            s["ref_ext"] = "jpg"
            s["p0"] = s.get("p", "")
            s["p"] = (s.get("p", "").rstrip() + PROMPT_SUFFIX).strip()
            manifest[str(n)] = {"cut": cut_path, "credit": norm_credit(s.get("credit"), url)}
            log("shot", n, "cutout ok", cut.size)
        except Exception as e:  # noqa: BLE001
            log("shot", n, "FALLBACK to normal image:", repr(e))
    json.dump(shots, open(os.path.join(work, "shots_final.json"), "w"))
    json.dump(manifest, open(os.path.join(work, "manifest.json"), "w"), indent=1)
    # the workflow substitutes this file for the SHOTS env var (too large for an env var)
    open(os.path.join(work, "shots_final.b64"), "w").write(
        base64.b64encode(open(os.path.join(work, "shots_final.json"), "rb").read()).decode())
    log("prepared %d real item(s)" % len(manifest))
    return manifest


def cmd_composite(work, kout, ep_dir, detect=False):
    mpath = os.path.join(work, "manifest.json")
    if not os.path.exists(mpath):
        log("no manifest, nothing to do")
        return []
    manifest = json.load(open(mpath))
    credits = []
    for n, info in sorted(manifest.items(), key=lambda kv: int(kv[0])):
        try:
            gen_path = find_generated(kout, n)
            if not gen_path:
                raise FileNotFoundError("no generated image for shot %s" % n)
            cut = Image.open(info["cut"]).convert("RGBA")
            gen = Image.open(gen_path)
            gen.load()
            out, box = paste_cutout(gen, cut, detect)
            tmp = gen_path + ".tmp.jpg"
            out.save(tmp, "JPEG", quality=92)
            os.replace(tmp, gen_path)
            os.makedirs(ep_dir, exist_ok=True)
            shutil.copyfile(info["cut"], os.path.join(ep_dir, "cut_%s.png" % n))
            credits.append(dict(shot=int(n), **info["credit"]))
            log("shot", n, "pasted at", box)
        except Exception as e:  # noqa: BLE001
            log("shot", n, "FALLBACK, generated image kept:", repr(e))
    if credits:
        json.dump(credits, open(os.path.join(ep_dir, "credits.json"), "w"), indent=1, ensure_ascii=False)
    return credits


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("prepare")
    a.add_argument("--shots", required=True, help="shots JSON file")
    a.add_argument("--work", required=True)
    b = sub.add_parser("composite")
    b.add_argument("--work", required=True)
    b.add_argument("--kout", required=True)
    b.add_argument("--ep-dir", required=True)
    b.add_argument("--detect", action="store_true", default=os.environ.get("REAL_DETECT") == "1")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "prepare":
            cmd_prepare(args.shots, args.work)
        else:
            cmd_composite(args.work, args.kout, args.ep_dir, args.detect)
    except Exception as e:  # noqa: BLE001  never break the episode run
        log("fatal, ignored:", repr(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
