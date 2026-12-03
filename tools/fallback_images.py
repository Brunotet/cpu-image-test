"""Queue-free fallback for the episode images.
Kaggle's T4 queue sometimes keeps the kernel waiting for hours. When that happens the workflow calls this script,
which draws the missing images with the FLUX.1-schnell space on Hugging Face straight from the GitHub runner (no Kaggle, no queue).
usage: fallback_images.py shots.json outdir
Writes outdir/NN.jpg for every shot that has no image there yet and prints how many images exist at the end."""
import json, os, sys, time, shutil
from PIL import Image

STYLE = ", simple hand drawn stick figure cartoon, thick black outlines, flat colors, plain white background, no text"
SPACE = "black-forest-labs/FLUX.1-schnell"

def fit(v, lo=256, hi=1024):
    return max(lo, min(hi, (int(v) // 16) * 16))

def client():
    from gradio_client import Client
    tok = os.environ.get("HF_TOKEN") or None
    try:
        return Client(SPACE, token=tok) if tok else Client(SPACE)
    except TypeError:
        return Client(SPACE, hf_token=tok) if tok else Client(SPACE)

def main():
    shots = json.load(open(sys.argv[1]))
    outdir = sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    c = None
    ok = 0
    t0 = time.time()
    for shot in shots:
        n = int(shot["n"])
        path = os.path.join(outdir, "%02d.jpg" % n)
        if os.path.exists(path) and os.path.getsize(path) > 5000:
            ok += 1
            continue
        prompt = str(shot.get("p") or shot.get("prompt") or "")
        if "stick" not in prompt.lower():
            prompt += STYLE
        w, h = int(shot.get("w") or 720), int(shot.get("h") or 1280)
        k = min(1.0, 1024.0 / max(w, h))
        w, h = fit(w * k), fit(h * k)
        done = False
        for attempt in range(5):
            try:
                if c is None:
                    c = client()
                res = c.predict(prompt[:900], 1000 + n * 7 + attempt, False, w, h, 4, api_name="/infer")
                src = res[0] if isinstance(res, (list, tuple)) else res
                im = Image.open(src).convert("RGB")
                if im.size[0] < 200:
                    raise ValueError("image too small")
                im.save(path, "JPEG", quality=92)
                ok += 1; done = True
                print("shot %02d ok %dx%d (%ds)" % (n, w, h, time.time() - t0), flush=True)
                break
            except Exception as e:
                msg = repr(e)[:160]
                print("shot %02d attempt %d: %s" % (n, attempt + 1, msg), flush=True)
                c = None
                time.sleep(6 + attempt * 10)
        if not done:
            print("shot %02d failed" % n)
    print("fallback images: %d of %d" % (ok, len(shots)))

if __name__ == "__main__":
    main()
