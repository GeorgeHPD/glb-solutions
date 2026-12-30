"""Local server telemetry. Never include frame contents, credentials or host addresses."""
from collections import deque
from functools import wraps
import json
import os
import subprocess
import sys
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


_sample_lock=threading.Lock()
_sample=None
_devices=None


def process_sample():
    result={}
    for proc in psutil.process_iter():
        if not proc.pid:
            continue
        try:
            with proc.oneshot():
                times=proc.cpu_times()
                result[(proc.pid,proc.create_time())]=(times.user+times.system,
                    proc.name()[:64],proc.memory_info().rss)
        except (psutil.Error,OSError):
            continue
    return result


def busiest(before,after,seconds,cores):
    rows=[]
    for key,(total,name,rss) in after.items():
        if key not in before:
            continue
        pid=key[0]
        usage=100*(total-before[key][0])/(seconds*cores)
        rows.append(dict(pid=pid,name="GLB Solutions" if pid==os.getpid() else name,
                         cpu=round(min(100,max(0,usage)),1),rss=rss))
    return sorted(rows,key=lambda r:(r["cpu"],r["rss"]),reverse=True)[:5]


def backing_sizes(devices,target):
    def contains(node):
        return node.get("maj:min")==target or any(contains(c) for c in node.get("children",[]))
    return [int(d["size"]) for d in devices if d.get("type")=="disk" and contains(d)]


def physical_disks(folder):
    global _devices
    if not sys.platform.startswith("linux"):
        return []
    try:
        dev=os.stat(folder).st_dev
        target=f"{os.major(dev)}:{os.minor(dev)}"
        if _devices is None or time.monotonic()-_devices[0]>120:
            raw=subprocess.check_output(["/usr/bin/lsblk","--json","--bytes","--output",
                "NAME,TYPE,SIZE,MAJ:MIN"],timeout=1.5,stderr=subprocess.DEVNULL)
            _devices=(time.monotonic(),json.loads(raw)["blockdevices"])
        return backing_sizes(_devices[1],target)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        return []


def cpu_sample():
    global _sample
    with _sample_lock:
        if _sample and time.monotonic()-_sample[0]<3:
            return _sample[1]
        cores=psutil.cpu_count() or 1
        before=process_sample()
        start=time.monotonic()
        cpu=psutil.cpu_percent(interval=1)
        after=process_sample()
        now=time.monotonic()
        report=dict(cpu=cpu,cores=cores,processes=busiest(before,after,now-start,cores))
        _sample=(now,report)
        return report


def system_stats(folder):
    ram=psutil.virtual_memory()
    disk=psutil.disk_usage(str(folder))
    return dict(**cpu_sample(),
                ram=ram.percent,ramTotal=ram.total,ramAvailable=ram.available,
                disk=round(100*disk.used/disk.total,1) if disk.total else 0,
                diskFree=disk.free,diskTotal=disk.total,diskUsed=disk.used,
                disks=physical_disks(folder),temp=temperature(),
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
