import os, sys, subprocess
os.environ['TM_SECRET'] = '__TM_SECRET__'
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-U', 'transformers', 'accelerate', 'bitsandbytes', 'requests'], check=False)

WORKER_SRC = r'''__WORKER_SRC__'''

open('/kaggle/working/worker.py', 'w').write(WORKER_SRC)
import torch
lanes = [('strong', '0')]
if torch.cuda.device_count() > 1:
    lanes.append(('fast', '1'))
else:
    print('Only one GPU found: running the strong lane only.', flush=True)
procs = []
for name, dev in lanes:
    env = dict(os.environ, LANE=name, CUDA_VISIBLE_DEVICES=dev, IDLE_LIMIT_SECONDS='__IDLE_SECONDS__')
    procs.append(subprocess.Popen([sys.executable, '/kaggle/working/worker.py'], env=env))
for p in procs:
    p.wait()
print('Worker finished.', flush=True)
