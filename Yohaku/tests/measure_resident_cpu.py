import sys, time, tempfile, statistics, os, random
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,sys.argv[1])
import win32api, win32process
from companion.ui import Controller,create_application,QSystemTrayIcon,QTimer
random.seed(42)
app=create_application()
with tempfile.TemporaryDirectory() as data, patch.object(QSystemTrayIcon,'isSystemTrayAvailable',return_value=True):
    c=Controller(app,data_path=Path(data)); c.panel.hide()
    started=time.monotonic(); cpu=time.process_time(); phase='warm'; samples=[]; frames=[0]
    c.animation_timer.timeout.connect(lambda:frames.__setitem__(0,frames[0]+1))
    def measure():
        global started,cpu,phase,samples
        now=time.monotonic(); current=time.process_time()
        samples.append(100*(current-cpu)/(now-started))
        started=now; cpu=current
        if len(samples) >= dict(warm=7,visible=30,hidden=70)[phase]:
            rss=win32process.GetProcessMemoryInfo(win32api.GetCurrentProcess())['WorkingSetSize']/1048576
            with open(os.environ['GITHUB_OUTPUT'], 'a') as report:
                print(f'{phase}={statistics.mean(samples):.3f}/{max(samples):.3f}/{frames[0]}/{rss:.1f}',file=report)
            if phase=='hidden':
                begin=time.perf_counter(); c.toggle_visibility(); app.processEvents()
                with open(os.environ['GITHUB_OUTPUT'], 'a') as report:
                    print(f'restore={1000*(time.perf_counter()-begin):.1f}',file=report)
                app.quit(); return
            if phase=='visible': c.hide_character(); phase='hidden'
            else: phase='visible'
            samples=[];frames[0]=0
    sampler=QTimer();sampler.timeout.connect(measure);sampler.start(1000);app.exec()
