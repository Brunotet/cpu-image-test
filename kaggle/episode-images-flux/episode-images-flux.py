import os, sys, subprocess, time, glob, json, base64, shutil, threading, queue, urllib.request, urllib.error
SHOTS = json.loads(__import__("base64").b64decode("W3sibiI6IDEsICJ3aG8iOiAiIiwgInAiOiAiYSBzdGljayBmaWd1cmUgd2F2aW5nLCBwbGFpbiB3aGl0ZSBiYWNrZ3JvdW5kIiwgInciOiAxMDI0LCAiaCI6IDU3NiwgInN0eWxlIjogIiwgc2ltcGxlIHN0aWNrIGZpZ3VyZSBjYXJ0b29uLCB0aGljayBibGFjayBvdXRsaW5lcywgZmxhdCBjb2xvcnMifV0=").decode())
W = '/kaggle/working'
M = '/tmp/models'
OUT = W + '/out'
START = time.time()
def watchdog():
    while True:
        time.sleep(5)
        if time.time() - START > 1800:
            print('WATCHDOG: aborting after 1800 s to protect GPU quota', flush=True)
            os._exit(2)
threading.Thread(target=watchdog, daemon=True).start()
os.makedirs(OUT, exist_ok=True)
os.makedirs(W + '/bin', exist_ok=True)
subprocess.run('nvidia-smi -L; free -g | head -2; nproc', shell=True)
t = time.time()
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'huggingface_hub', 'hf_transfer', 'pillow'])
os.environ['HF_HUB_ENABLE_HF_TRANSFER'] = '1'
from huggingface_hub import hf_hub_download
def grab(cands):
    last = None
    for repo, fn in cands:
        try:
            return hf_hub_download(repo, fn, local_dir=M)
        except Exception as e:
            last = e
            print('download failed', repo, fn, repr(e)[:160], flush=True)
    raise last
D = grab([('city96/FLUX.1-schnell-gguf', 'flux1-schnell-Q4_K_S.gguf'), ('city96/FLUX.1-schnell-gguf', 'flux1-schnell-Q4_0.gguf')])
V = grab([('black-forest-labs/FLUX.1-schnell', 'ae.safetensors'), ('Kijai/flux-fp8', 'flux-vae-bf16.safetensors')])
CL = grab([('comfyanonymous/flux_text_encoders', 'clip_l.safetensors')])
T5 = grab([('comfyanonymous/flux_text_encoders', 't5xxl_fp8_e4m3fn.safetensors')])
print('DOWNLOAD SECONDS', int(time.time() - t), flush=True)
for nm in ('sd-cli', 'sd-server'):
    c = glob.glob('/kaggle/input/**/' + nm, recursive=True)
    if not c:
        for dp, dn, fn in os.walk('/kaggle/input'):
            print('INPUT', dp, fn[:6], flush=True)
    print('found', nm, c, flush=True)
    if c:
        shutil.copy(c[0], W + '/bin/' + nm)
        os.chmod(W + '/bin/' + nm, 0o755)
BIN_CLI = W + '/bin/sd-cli'
BIN_SRV = W + '/bin/sd-server'
LD = '/usr/local/cuda/lib64:' + os.environ.get('LD_LIBRARY_PATH', '')
def genv(g):
    return dict(os.environ, LD_LIBRARY_PATH=LD, CUDA_VISIBLE_DEVICES=str(g))
STYLE = SHOTS[0].get('style') or ''
GEN = ['--diffusion-model', D, '--vae', V, '--clip_l', CL, '--t5xxl', T5, '--steps', '4', '--cfg-scale', '1.0', '--sampling-method', 'euler', '--offload-to-cpu', '--clip-on-cpu']
def wh(s):
    return int(s.get('w', 1024)) // 16 * 16, int(s.get('h', 576)) // 16 * 16
def png(s):
    return '%s/%02d.png' % (OUT, int(s['n']))
Q = queue.Queue()
for s in SHOTS:
    Q.put(s)
FAILED = []
PORT = {0: 18080, 1: 18081}
def start_server(g, extra):
    log = open('/tmp/server%d.log' % g, 'w')
    return subprocess.Popen([BIN_SRV, '--listen-ip', '127.0.0.1', '--listen-port', str(PORT[g]), '--seed', '-1'] + GEN + extra, env=genv(g), stdout=log, stderr=subprocess.STDOUT)
# REAL-ITEM PATCH begin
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
# REAL-ITEM PATCH end
def _http_gen_plain(g, s):
    w, h = wh(s)
    body = json.dumps({'prompt': s['p'] + STYLE, 'n': 1, 'size': '%dx%d' % (w, h), 'response_format': 'b64_json'}).encode()
    req = urllib.request.Request('http://127.0.0.1:%d/v1/images/generations' % PORT[g], data=body, headers={'Content-Type': 'application/json'})
    resp = json.loads(urllib.request.urlopen(req, timeout=900).read())
    return base64.b64decode(resp['data'][0]['b64_json'])
def http_gen(g, s):
    return _http_gen_plain(g, dict(s, p=s.get('p0', s['p'])) if s.get('ref_b64') else s)
def drain(g, p):
    got_any = False
    while True:
        try:
            s = Q.get_nowait()
        except queue.Empty:
            return 'done'
        n = int(s['n'])
        ok = False
        tries = 0
        while True:
            if p.poll() is not None:
                break
            try:
                t1 = time.time()
                data = http_gen(g, s)
                open(png(s), 'wb').write(data)
                ok = True
                print('SRV %02d gpu%d %.1f s (t=%d)' % (n, g, time.time() - t1, time.time() - START), flush=True)
                break
            except urllib.error.HTTPError as e:
                body = ''
                try:
                    body = e.read()[:300]
                except Exception:
                    pass
                print('HTTP', e.code, body, flush=True)
                if e.code in (502, 503) and not got_any and tries < 60:
                    tries += 1
                    time.sleep(8)
                    continue
                break
            except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
                if not got_any and tries < 60:
                    tries += 1
                    time.sleep(8)
                    continue
                print('conn error', repr(e)[:150], flush=True)
                break
            except Exception as e:
                print('gen error', repr(e)[:200], flush=True)
                break
        if ok:
            got_any = True
        else:
            FAILED.append(s)
            return 'error' if got_any else 'dead_early'
def serve(g):
    for extra in (['--mmap'], []):
        p = start_server(g, extra)
        st = drain(g, p)
        p.terminate()
        print('server gpu%d extra=%s status=%s' % (g, extra, st), flush=True)
        if st != 'dead_early':
            return
        Q.put(FAILED.pop())
        os.system('tail -n 25 /tmp/server%d.log' % g)
        time.sleep(3)
ths = [threading.Thread(target=serve, args=(g,)) for g in (0, 1)]
for th in ths:
    th.start()
for th in ths:
    th.join()
print('SERVER PHASE SECONDS', int(time.time() - START), flush=True)
left = list(FAILED)
while not Q.empty():
    left.append(Q.get_nowait())
left = [s for s in left if not os.path.exists(png(s))]
print('LEFT FOR CLI FALLBACK', len(left), flush=True)
def cli_worker(g, LQ):
    while True:
        try:
            s = LQ.get_nowait()
        except queue.Empty:
            return
        w, h = wh(s)
        cmd = [BIN_CLI] + GEN + ['--width', str(w), '--height', str(h), '--seed', str(1000 + int(s['n'])), '-p', s.get('p0', s['p']) + STYLE, '-o', png(s)]
        t1 = time.time()
        r = subprocess.run(cmd, env=genv(g), capture_output=True, text=True)
        print('CLI %02d gpu%d %.1f s rc=%s' % (int(s['n']), g, time.time() - t1, r.returncode), flush=True)
        if r.returncode != 0:
            print(((r.stdout or '') + (r.stderr or ''))[-600:], flush=True)
if left:
    LQ = queue.Queue()
    for s in left:
        LQ.put(s)
    cths = [threading.Thread(target=cli_worker, args=(g, LQ)) for g in (0, 1)]
    for th in cths:
        th.start()
    for th in cths:
        th.join()
from PIL import Image
for f in glob.glob(OUT + '/*.png'):
    Image.open(f).convert('RGB').save(f[:-4] + '.jpg', quality=92)
    os.remove(f)
shutil.rmtree(W + '/bin', ignore_errors=True)
print('IMAGES', len(glob.glob(OUT + '/*.jpg')), 'of', len(SHOTS), flush=True)
print('TOTAL', int(time.time() - START), 's', flush=True)