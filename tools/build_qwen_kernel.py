import os

src = open('tools/qwen_worker.py').read()
tpl = open('tools/qwen_launcher_template.py').read()
idle = str(int(os.environ.get('IDLE_MINUTES', '30')) * 60)
out = tpl.replace('__WORKER_SRC__', src).replace('__TM_SECRET__', os.environ['TM_SECRET']).replace('__IDLE_SECONDS__', idle)
open('k/launcher.py', 'w').write(out)
print('built launcher', len(out), 'bytes')
