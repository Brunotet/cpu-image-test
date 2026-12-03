import json, time, urllib.request, sys
P = "A stick figure with shocked eyes holds a bright red apple, centered, thick black outlines, plain white background"
def horde():
    body = {"prompt": P, "params": {"width": 576, "height": 1024, "steps": 8, "n": 1, "sampler_name": "k_euler", "cfg_scale": 1}, "models": ["Flux.1-Schnell fp8 (Compact)"], "nsfw": False, "r2": True}
    req = urllib.request.Request("https://aihorde.net/api/v2/generate/async", data=json.dumps(body).encode(), headers={"apikey": "0000000000", "Content-Type": "application/json", "Client-Agent": "episode-fallback:1:probe"})
    try:
        r = json.load(urllib.request.urlopen(req, timeout=60)); print("horde submit", r)
    except Exception as e:
        print("horde submit FAIL", repr(e), getattr(e, "read", lambda: b"")()[:300]); return
    rid = r["id"]; t0 = time.time()
    while time.time() - t0 < 420:
        s = json.load(urllib.request.urlopen("https://aihorde.net/api/v2/generate/check/" + rid, timeout=30))
        print("horde", int(time.time() - t0), s.get("queue_position"), s.get("wait_time"), "done" if s.get("done") else "")
        if s.get("done"): break
        time.sleep(20)
    try:
        st = json.load(urllib.request.urlopen("https://aihorde.net/api/v2/generate/status/" + rid, timeout=30))
        g = st.get("generations") or []; print("horde result", len(g), (g[0]["img"][:60] if g else ""))
    except Exception as e: print("horde status FAIL", repr(e))
def hf():
    try:
        from gradio_client import Client
        c = Client("black-forest-labs/FLUX.1-schnell")
        out = c.predict(P, 0, True, 576, 1024, 4, api_name="/infer"); print("hf OK", out)
    except Exception as e: print("hf FAIL", repr(e)[:300])
horde(); hf()
