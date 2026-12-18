import os, sys, subprocess, time, glob, json, base64, shutil, threading, queue, urllib.request, urllib.error
SHOTS = json.loads(__import__("base64").b64decode("e30=").decode())
W = '/kaggle/working'
M = '/tmp/models'
OUT = W + '/out'
START = time.time()
def watchdog():
    while True:
        time.sleep(5)
        if time.time() - START > 2700:
            print('WATCHDOG: aborting after 2700 s to protect GPU quota', flush=True)
            os._exit(2)
threading.Thread(target=watchdog, daemon=True).start()
os.makedirs(OUT, exist_ok=True)
os.makedirs(W + '/bin', exist_ok=True)
subprocess.run('nvidia-smi -L; free -g | head -2; nproc', shell=True)
t = time.time()
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'huggingface_hub', 'hf_transfer', 'pillow'])
os.environ['HF_HUB_ENABLE_HF_TRANSFER'] = '1'
from huggingface_hub import hf_hub_download
R = 'abenzerps/Qwen-Image-2.1-Turbo-Quantized'
D = hf_hub_download(R, 'qwen-image-2.1-turbo-Q4_K_M.gguf', local_dir=M)
TE = hf_hub_download(R, 'text_encoders/qwen3vl_8b_int8_convrot.safetensors', local_dir=M)
V = hf_hub_download(R, 'vae/qwen_image_2.1_vae_bf16.safetensors', local_dir=M)
print('DOWNLOAD SECONDS', int(time.time() - t), flush=True)
for nm in ('sd-cli', 'sd-server'):
    c = glob.glob('/kaggle/input/**/bin/' + nm, recursive=True)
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
GEN = ['--diffusion-model', D, '--llm', TE, '--vae', V, '--sigmas', 'qwen-image-2.1-turbo', '--steps', '8', '--cfg-scale', '1.0', '--sampling-method', 'euler', '--offload-to-cpu']
def wh(s):
    return int(s.get('w', 1024)), int(s.get('h', 576))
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
def http_gen(g, s):
    w, h = wh(s)
    body = json.dumps({'prompt': s['p'] + STYLE, 'n': 1, 'size': '%dx%d' % (w, h), 'response_format': 'b64_json'}).encode()
    req = urllib.request.Request('http://127.0.0.1:%d/v1/images/generations' % PORT[g], data=body, headers={'Content-Type': 'application/json'})
    resp = json.loads(urllib.request.urlopen(req, timeout=900).read())
    return base64.b64decode(resp['data'][0]['b64_json'])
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
        cmd = [BIN_CLI] + GEN + ['--width', str(w), '--height', str(h), '--seed', str(1000 + int(s['n'])), '-p', s['p'] + STYLE, '-o', png(s)]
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
