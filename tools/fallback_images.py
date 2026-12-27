"""Queue-free fallback for the episode images.
Kaggle's T4 queue sometimes keeps the kernel waiting for hours. When that happens the workflow calls this script,
which draws the missing images with FLUX.1-schnell (Cloudflare Workers AI when CF_ACCOUNT_ID and CF_API_TOKEN are set, otherwise the Hugging Face space, which needs HF_TOKEN for more than a few images) straight from the GitHub runner (no Kaggle, no queue).
usage: fallback_images.py shots.json outdir
Writes outdir/NN.jpg for every shot that has no image there yet and prints how many images exist at the end."""
import json, os, sys, time, shutil
from PIL import Image

STYLE = ", hand-drawn 2D explainer cartoon illustration, wide shot showing the whole scene with every character fully visible, stick-figure characters with a big round white head and a thick uneven black outline, muted earthy palette of beige, olive, dusty maroon and slate blue, a fully painted background place with a few props, soft shading, subtle paper texture, no text"
SPACE = "black-forest-labs/FLUX.1-schnell"

CF_DEAD = False   # Cloudflare's free daily allowance is used up: stop asking it for the rest of the run
HF_DEAD = False   # the anonymous Hugging Face space ran out of GPU quota

def fit(v, lo=256, hi=1024):
    return max(lo, min(hi, (int(v) // 16) * 16))

def cf_image(prompt, n, attempt, w, h):
    """FLUX.1-schnell on Cloudflare Workers AI (free daily allowance). Returns a PIL image or None when the secrets are missing."""
    import base64, io, json, urllib.request, urllib.error
    acct, tok = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
    if not acct or not tok:
        return None
    req = urllib.request.Request(
        "https://api.cloudflare.com/client/v4/accounts/%s/ai/run/@cf/black-forest-labs/flux-1-schnell" % acct,
        data=json.dumps({"prompt": (prompt + (" (variation %d)" % attempt if attempt else ""))[:2000], "steps": 6}).encode(),
        headers=({"X-Auth-Email": os.environ["CF_EMAIL"], "X-Auth-Key": tok} if os.environ.get("CF_EMAIL") else {"Authorization": "Bearer " + tok}) | {"Content-Type": "application/json"})
    try:
        r = json.load(urllib.request.urlopen(req, timeout=120))
    except urllib.error.HTTPError as e:
        body = e.read()[:300]
        print("cloudflare error:", e.code, body)
        global CF_DEAD
        if e.code == 429 and (b"daily" in body or b"neurons" in body or b"allocation" in body):
            CF_DEAD = True
        raise
    img = Image.open(io.BytesIO(base64.b64decode(r["result"]["image"]))).convert("RGB")
    # the model draws a square picture and the new pictures are fully painted scenes (no white page): fill the shot's shape by cropping the square (cover), never with white bars
    side = max(w, h)
    img = img.resize((side, side))
    return img.crop(((side - w) // 2, (side - h) // 2, (side - w) // 2 + w, (side - h) // 2 + h))

def client():
    from gradio_client import Client
    tok = os.environ.get("HF_TOKEN") or None
    try:
        return Client(SPACE, token=tok) if tok else Client(SPACE)
    except TypeError:
        return Client(SPACE, hf_token=tok) if tok else Client(SPACE)

def main():
    global CF_DEAD, HF_DEAD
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
        prompt += STYLE          # always the short painted-explainer style (the Brain's long style string would not fit FLUX's prompt limit)
        w, h = int(shot.get("w") or 720), int(shot.get("h") or 1280)
        k = min(1.0, 1024.0 / max(w, h))
        w, h = fit(w * k), fit(h * k)
        done = False
        for attempt in range(5):
            if CF_DEAD and HF_DEAD:
                break
            im, used_hf = None, False
            try:
                im = None if CF_DEAD else cf_image(prompt, n, attempt, w, h)
                if im is None:
                    if HF_DEAD:
                        break
                    used_hf = True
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
                if CF_DEAD:
                    print("cloudflare allowance used up, switching to the Hugging Face space", flush=True)
                if used_hf and any(k in msg.lower() for k in ("quota", "exceeded", "unauthorized", "log in")):
                    HF_DEAD = True
                    print("hugging face space refuses more images (quota)", flush=True)
                c = None
                time.sleep(2 if CF_DEAD else 6 + attempt * 10)
        if not done:
            print("shot %02d failed" % n)
        if CF_DEAD and HF_DEAD:
            print("no image provider left, stopping")
            break
    print("fallback images: %d of %d" % (ok, len(shots)))

if __name__ == "__main__":
    main()
