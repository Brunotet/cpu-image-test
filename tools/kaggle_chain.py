#!/usr/bin/env python3
"""Kaggle image chain on the new account.

1. episode-images-qwen  (Qwen-Image Turbo via stable-diffusion.cpp)  - gives up if it is still queued after QWEN_QUEUE_MIN minutes
2. episode-images-flux  (FLUX.1-schnell via stable-diffusion.cpp)     - gives up if it is still queued after FLUX_QUEUE_MIN minutes
The caller then uses Cloudflare / Hugging Face (tools/fallback_images.py) for whatever is still missing.

A kernel that gives up (queued too long, running too long) is deleted so it can never start later and burn GPU quota.
Every push also carries a run time limit (-t) and the notebooks have their own watchdog.

usage: kaggle_chain.py <out_dir>        env: KAGGLE_API_TOKEN, SHOTS_B64, [real/shots_final.b64]
Exit code is always 0; the number of jpg files in <out_dir> tells the result.
"""
import base64
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

KOUT = sys.argv[1] if len(sys.argv) > 1 else "kout"
USER = os.environ.get("KAGGLE_USER", "creatyoasis")
SHOTS_B64 = os.environ["SHOTS_B64"]
N = len(json.loads(base64.b64decode(SHOTS_B64)))
if os.path.exists("real/shots_final.b64"):
    SHOTS_B64 = open("real/shots_final.b64").read().strip()
    print("using shots with real-item references", flush=True)

PLAN = [
    # name, minutes allowed in the queue, minutes allowed to run, push time limit in seconds
    ("episode-images-qwen", int(os.environ.get("QWEN_QUEUE_MIN", "30")), 50, 3000),
    ("episode-images-flux", int(os.environ.get("FLUX_QUEUE_MIN", "20")), 35, 2000),
]


def log(*a):
    print(*a, flush=True)


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def count():
    return len(glob.glob(os.path.join(KOUT, "**", "*.jpg"), recursive=True))


def quota_left():
    """Seconds of GPU quota left, or None when it cannot be read."""
    try:
        from kaggle.api.kaggle_api_extended import KaggleApi
        import kagglesdk.kernels.types.kernels_api_service as t
        api = KaggleApi()
        api.authenticate()
        with api.build_kaggle_client() as k:
            r = k.kernels.kernels_api_client.get_accelerator_quota_statistics(t.ApiGetAcceleratorQuotaStatisticsRequest())
        g = r.to_dict().get("gpuQuota", {})
        sec = lambda v: float(str(v).rstrip("s") or 0)
        left = sec(g.get("totalTimeAllowed", 0)) - sec(g.get("timeUsed", 0)) - sec(g.get("timeReserved", 0))
        log("GPU quota: used %ss of %ss, refresh %s" % (g.get("timeUsed"), g.get("totalTimeAllowed"), r.to_dict().get("quotaRefreshTime")))
        return left
    except Exception as e:
        log("could not read the GPU quota:", repr(e)[:160])
        return None


def status(slug):
    r = run(["kaggle", "kernels", "status", slug])
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    m = re.search(r"KernelWorkerStatus\.(\w+)", out)
    if m:
        return m.group(1)
    if "Cannot access" in out or "not found" in out.lower() or "404" in out:
        return "NOTFOUND"
    return "UNKNOWN"


def build(name):
    d = "/tmp/k_" + name
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree("kaggle/" + name, d)
    meta = json.load(open(d + "/kernel-metadata.json"))
    code = os.path.join(d, meta["code_file"])
    lines = open(code).read().split("\n")
    idx = [i for i, l in enumerate(lines) if l.startswith("SHOTS = json.loads(")]
    assert len(idx) == 1, "expected one SHOTS line in %s, found %d" % (name, len(idx))
    q = chr(34)
    lines[idx[0]] = "SHOTS = json.loads(__import__(" + q + "base64" + q + ").b64decode(" + q + SHOTS_B64 + q + ").decode())"
    open(code, "w").write("\n".join(lines))
    return d, meta["id"]


def stop(slug, why):
    log("stopping %s (%s): deleting the kernel so its session cannot start later" % (slug, why))
    r = run(["kaggle", "kernels", "delete", "-y", slug])
    log(((r.stdout or "") + (r.stderr or "")).strip()[-200:])


def fetch(slug, name):
    best = 0
    for t in range(6):
        shutil.rmtree(KOUT, ignore_errors=True)
        os.makedirs(KOUT, exist_ok=True)
        r = run(["kaggle", "kernels", "output", slug, "-p", KOUT])
        got = count()
        log("output attempt %d: %d of %d images" % (t + 1, got, N))
        best = max(best, got)
        if got >= N:
            break
        time.sleep(30)
    return best


def try_kernel(name, qlim, rlim, tlimit):
    d, slug = build(name)
    log("=== %s: pushing (queue limit %d min, run limit %d min)" % (slug, qlim, rlim))
    p = run(["kaggle", "kernels", "push", "-p", d, "-t", str(tlimit)])
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    log(out[-300:])
    if p.returncode != 0 or "successfully pushed" not in out:
        log("push refused")
        stop(slug, "push refused")
        return "push-failed"
    t0 = time.time()
    run_start = None
    last, beat = "", 0
    while True:
        s = status(slug)
        el = (time.time() - t0) / 60
        if s != last:
            log("[%4.1f min] %s" % (el, s))
            last = s
        elif time.time() - beat > 300:
            log("[%4.1f min] still %s" % (el, s))
            beat = time.time()
        if s == "COMPLETE":
            got = fetch(slug, name)
            return "ok" if got >= N else ("partial" if got > 0 else "empty")
        if s in ("ERROR", "CANCEL_ACKNOWLEDGED", "CANCELACKNOWLEDGED"):
            fetch(slug, name)
            return "error"
        if s == "RUNNING" and run_start is None:
            run_start = time.time()
        if s == "QUEUED" and el > qlim:
            stop(slug, "queued for %d min" % qlim)
            return "queue-timeout"
        if run_start and (time.time() - run_start) / 60 > rlim:
            stop(slug, "running longer than %d min" % rlim)
            return "run-timeout"
        if el > qlim + rlim + 10:
            stop(slug, "overall limit")
            return "overall-timeout"
        time.sleep(20)


def main():
    os.makedirs(KOUT, exist_ok=True)
    left = quota_left()
    if left is not None and left < 900:
        log("less than 15 minutes of Kaggle GPU quota left, skipping the kernels")
        return
    for name, qlim, rlim, tlimit in PLAN:
        res = try_kernel(name, qlim, rlim, tlimit)
        log("=== %s result: %s (%d of %d images)" % (name, res, count(), N))
        for f in glob.glob(os.path.join(KOUT, "*.log")):
            shutil.copy(f, "/tmp/%s.log" % name)
        if res in ("ok", "partial"):
            break
        shutil.rmtree(KOUT, ignore_errors=True)
        os.makedirs(KOUT, exist_ok=True)


if __name__ == "__main__":
    main()
