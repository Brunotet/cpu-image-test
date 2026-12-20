import os, sys, subprocess, time, glob, shutil, threading
W = '/kaggle/working'
START = time.time()
def watchdog():
    while True:
        time.sleep(5)
        if time.time() - START > 3300:
            print('WATCHDOG: aborting after 3300 s', flush=True)
            os._exit(2)
threading.Thread(target=watchdog, daemon=True).start()
os.makedirs(W + '/bin', exist_ok=True)
def sh(c):
    print('$', c, flush=True)
    subprocess.run(c, shell=True, executable='/bin/bash')
sh('nvidia-smi -L; nvcc --version | tail -2; nproc; free -g | head -2')
subprocess.run(['git', 'clone', '--depth', '1', '--recursive', 'https://github.com/leejet/stable-diffusion.cpp'], cwd=W)
sd = W + '/stable-diffusion.cpp'
sh('cd ' + sd + ' && git log -1 --format=%H-%cd')
cu = (glob.glob('/usr/**/libcuda.so*', recursive=True) + glob.glob('/lib/**/libcuda.so*', recursive=True) + [''])[0]
print('libcuda =', cu, flush=True)
os.makedirs('/tmp/stubs', exist_ok=True)
for nm in ('libcuda.so', 'libcuda.so.1'):
    if cu and not os.path.exists('/tmp/stubs/' + nm):
        os.symlink(cu, '/tmp/stubs/' + nm)
os.environ['LD_LIBRARY_PATH'] = '/usr/local/cuda/lib64:' + os.environ.get('LD_LIBRARY_PATH', '')
benv = dict(os.environ, LIBRARY_PATH='/tmp/stubs:' + os.environ.get('LIBRARY_PATH', ''))
tb = time.time()
subprocess.run(['cmake', '-B', 'build', '-DCMAKE_BUILD_TYPE=Release', '-DSD_CUDA=ON', '-DCMAKE_CUDA_ARCHITECTURES=75', '-DCMAKE_LIBRARY_PATH=/tmp/stubs', '-DCMAKE_EXE_LINKER_FLAGS=-L/tmp/stubs -Wl,-rpath-link,/tmp/stubs'], cwd=sd, env=benv)
subprocess.run(['cmake', '--build', 'build', '--config', 'Release', '-j', str(os.cpu_count())], cwd=sd, env=benv)
print('BUILD SECONDS', int(time.time() - tb), flush=True)
for nm in ('sd-cli', 'sd-server', 'sd'):
    p = sd + '/build/bin/' + nm
    if os.path.exists(p):
        shutil.copy(p, W + '/bin/' + nm)
        os.chmod(W + '/bin/' + nm, 0o755)
print('##BEGIN bins', flush=True)
sh('ls -la ' + W + '/bin')
print('##END bins', flush=True)
print('##BEGIN ldd', flush=True)
sh('ldd ' + W + '/bin/sd-cli | head -40')
print('##END ldd', flush=True)
print('##BEGIN clihelp', flush=True)
sh(W + '/bin/sd-cli --help 2>&1 | head -160')
print('##END clihelp', flush=True)
print('##BEGIN serverhelp', flush=True)
sh('if [ -x ' + W + '/bin/sd-server ]; then ' + W + '/bin/sd-server --help 2>&1 | head -130; else echo no sd-server; fi')
print('##END serverhelp', flush=True)
print('##BEGIN serverreadme', flush=True)
sh('ls ' + sd + '/examples; head -160 ' + sd + '/examples/server/README.md 2>&1')
print('##END serverreadme', flush=True)
shutil.rmtree(sd, ignore_errors=True)
print('TOTAL', int(time.time() - START), 's', flush=True)