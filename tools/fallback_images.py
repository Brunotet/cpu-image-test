"""Queue-free fallback for the episode images.
Kaggle's T4 queue sometimes keeps the kernel waiting for hours. When that happens the workflow calls this script,
which draws the missing images through a free hosted FLUX endpoint straight from the GitHub runner (no GPU, no queue).
usage: fallback_images.py shots.json outdir
Writes outdir/NN.jpg for every shot that has no image there yet and prints how many images exist at the end."""
import json, os, sys, time, urllib.parse, urllib.request, io
from concurrent.futures import ThreadPoolExecutor

STYLE = ", simple hand drawn stick figure cartoon, thick black outlines, flat colors, plain white background, no text"
ENDPOINTS = [
    "https://image.pollinations.ai/prompt/{p}?width={w}&height={h}&model=flux&nologo=true&seed={s}&private=true",
    "https://image.pollinations.ai/prompt/{p}?width={w}&height={h}&nologo=true&seed={s}",
]

def fit(v, lo=256, hi=1024):
    v = int(v or 768)
    return max(lo, min(hi, (v // 16) * 16))

def one(args):
    shot, outdir = args
    n = int(shot["n"])
    path = os.path.join(outdir, "%02d.jpg" % n)
    if os.path.exists(path) and os.path.getsize(path) > 5000:
        return path
    prompt = str(shot.get("p") or shot.get("prompt") or "")
    if "stick" not in prompt.lower():
        prompt += STYLE
    w, h = shot.get("w"), shot.get("h")
    # keep the portrait ratio of the shot, scaled so the longest side is at most 1024
    w, h = int(w or 720), int(h or 1280)
    k = min(1.0, 1024.0 / max(w, h))
    w, h = fit(w * k), fit(h * k)
    last = ""
    for attempt in range(6):
        url = ENDPOINTS[attempt % len(ENDPOINTS)].format(p=urllib.parse.quote(prompt[:900]), w=w, h=h, s=1000 + n * 7 + attempt)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (episode-fallback)"})
            data = urllib.request.urlopen(req, timeout=150).read()
            from PIL import Image
            im = Image.open(io.BytesIO(data)).convert("RGB")
            if im.size[0] < 200 or len(data) < 5000:
                raise ValueError("image too small")
            im.save(path, "JPEG", quality=92)
            return path
        except Exception as e:
            last = repr(e)[:120]
            time.sleep(4 + attempt * 4)
    print("shot %02d failed: %s" % (n, last))
    return None

def main():
    shots = json.load(open(sys.argv[1]))
    outdir = sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as ex:
        res = list(ex.map(one, [(s, outdir) for s in shots]))
    ok = sum(1 for r in res if r)
    print("fallback images: %d of %d" % (ok, len(shots)))

if __name__ == "__main__":
    main()
