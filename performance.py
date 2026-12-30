"""Local server telemetry. Never include frame contents, credentials or host addresses."""
from collections import deque
from functools import wraps
import threading
import time

import psutil

_lock = threading.Lock()
_calls = {"falls":deque(maxlen=100),"vehicles":deque(maxlen=100)}
_active = dict.fromkeys(_calls,0)


def measure(kind):
    def decorate(fn):
        @wraps(fn)
        def measured(*args,**kwargs):
            start=time.monotonic()
            with _lock:
                _active[kind]+=1
            outcome="error"
            try:
                answer=fn(*args,**kwargs)
                outcome="uncertain" if answer is None or answer=="" else "ok"
                return answer
            finally:
                with _lock:
                    _active[kind]-=1
                    _calls[kind].append((time.monotonic()-start,outcome))
        return measured
    return decorate


def ai_metrics():
    with _lock:
        return {k:dict(active=_active[k],total=len(calls),
                       errors=sum(s=="error" for _,s in calls),
                       uncertain=sum(s=="uncertain" for _,s in calls),
                       mean=round(sum(t for t,_ in calls)/len(calls),2) if calls else None,
                       last=round(calls[-1][0],2) if calls else None)
                for k,calls in _calls.items()}


def temperature():
    try:
        sensors=psutil.sensors_temperatures()
        values=[item.current for name,items in sensors.items()
                if name in ("coretemp","k10temp","cpu_thermal","zenpower")
                for item in items if item.current and 0<item.current<150]
        return round(max(values),1) if values else None
    except (AttributeError,OSError,ValueError,psutil.Error):
        return None


def system_stats(folder):
    ram=psutil.virtual_memory()
    disk=psutil.disk_usage(str(folder))
    return dict(cpu=psutil.cpu_percent(interval=.15),cores=psutil.cpu_count(),
                ram=ram.percent,ramTotal=ram.total,ramAvailable=ram.available,
                disk=disk.percent,diskFree=disk.free,temp=temperature(),
                uptime=max(0,int(time.time()-psutil.boot_time())),ai=ai_metrics())


def camera_stats(camera,worker,now):
    samples=[t for t in worker.timestamps if now-t<6] if worker else []
    live=bool(worker and worker.frame and now-worker.last_frame<3)
    fps=round((len(samples)-1)/(samples[-1]-samples[0]),1) if (
        live and len(samples)>1 and samples[-1]>samples[0]) else 0
    return dict(name=camera["name"],live=live,fps=fps,
                status=worker.status if worker else "Parada",
                resolution=worker.resolution if worker else "",
                review=worker.review_status if worker else "")
