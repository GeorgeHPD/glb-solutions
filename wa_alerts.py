"""Optional WhatsApp Web adapter. The browser speaks only through private pipes."""
import base64
import hashlib
import json
import os
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import threading

import camera_store
from telegram import Alerts

ROOT = Path(__file__).resolve().parent / "whatsapp"


def chrome_path():
    if os.name == "nt":
        for key in ("ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA"):
            chrome = Path(os.getenv(key,"")) / "Google/Chrome/Application/chrome.exe"
            if chrome.is_file():
                return str(chrome)
    return shutil.which("google-chrome-stable") or shutil.which("google-chrome")


class Bridge:
    def __init__(self, folder):
        tag = hashlib.sha256(os.fsencode(folder.resolve())).hexdigest()[:16]
        self.profile = Path.home()/".local/share/glb-solutions"/("wa-"+tag)
        self.marker = folder/"whatsapp-on"
        self.lock = threading.RLock()
        self.writer = threading.Lock()
        self.process = None
        self.generation = 0
        self.retries = 0
        self.responses = {}
        self.revision = 0
        self.reset("stopped")

    def reset(self, state):
        self.state = state
        self.groups = {}
        self.account = ""
        self.qr = b""

    def resume(self):
        if self.marker.exists():
            try:
                self.start()
            except (ValueError,OSError):
                self.state = "error"

    def start(self, expected=None):
        with self.lock:
            if self.process or (expected is not None and expected!=self.generation):
                return
            node, chrome = shutil.which("node"), chrome_path()
            if not node or not chrome or not (ROOT/"node_modules/whatsapp-web.js").is_dir():
                raise ValueError("Dependências ausentes. Execute instalar-whatsapp.sh no servidor Ubuntu.")
            self.profile.mkdir(mode=0o700,parents=True,exist_ok=True)
            self.generation += 1
            if expected is None:
                self.retries=0
            env = {k:v for k,v in os.environ.items() if k.upper() in {
                "HOME","USER","LOGNAME","LANG","PATH","TMP","TEMP","SYSTEMROOT","PROGRAMFILES",
                "PROGRAMFILES(X86)","LOCALAPPDATA","APPDATA","USERPROFILE","COMSPEC","PATHEXT"}}
            proc=subprocess.Popen([node,str(ROOT/"bridge.cjs"),str(self.profile),chrome],
                cwd=ROOT,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            self.process=proc
            self.reset("starting")
            threading.Thread(target=self.read,args=(proc,),daemon=True).start()

    def read(self,proc):
        try:
            for line in proc.stdout:
                try:
                    data=json.loads(line)
                    if not isinstance(data,dict):
                        continue
                    with self.lock:
                        if self.process is not proc:
                            return
                        if "reply" in data:
                            reply=self.responses.get(data["reply"])
                            if reply:
                                reply.put(data.get("ok") is True)
                        elif self.state!="stopping" and "state" in data:
                            self.update(data)
                except (TypeError, ValueError, KeyError):
                    continue
        finally:
            proc.wait()
            with self.lock:
                if self.process is proc:
                    self.process=None
                    for reply in self.responses.values():
                        reply.put(False)
                    if self.state in ("stopping","stopped","expired","qr"):
                        self.marker.unlink(missing_ok=True)
                        self.reset("stopped" if self.state=="stopping" else "expired")
                    elif self.marker.exists() and self.retries<4:
                        self.reset("retry")
                        self.retries+=1
                        timer=threading.Timer(5*2**self.retries,self.start,args=(self.generation,))
                        timer.daemon=True
                        timer.start()
                    else:
                        self.reset("error")

    def update(self,data):
        self.reset(data["state"])
        if self.state=="qr":
            self.qr=base64.b64decode(data["qr"],validate=True)
            self.revision+=1
        elif self.state=="ready":
            self.account=data["account"]
            self.groups={g["id"]:g["name"] for g in data["groups"] if g["id"].endswith("@g.us")}
            self.retries=0
            try:
                self.marker.touch(mode=0o600)
            except OSError:
                self.state="error"

    def request(self,action,**params):
        ident=secrets.token_hex(12)
        reply=queue.SimpleQueue()
        wire=json.dumps(dict(id=ident,action=action,**params)).encode()+b"\n"
        with self.lock:
            proc=self.process
            if action=="stop":
                self.marker.unlink(missing_ok=True)
                self.generation+=1
                self.reset("stopping" if proc else "stopped")
                if not proc:
                    return
            elif self.state!="ready" or not proc:
                raise ValueError("WhatsApp desconectado.")
            self.responses[ident]=reply
        try:
            with self.writer:
                proc.stdin.write(wire)
                proc.stdin.flush()
            if action!="stop" and not reply.get(timeout=25):
                raise ValueError("Envio ou consulta recusada pelo WhatsApp.")
        except (OSError,queue.Empty):
            raise ValueError("Sem confirmação do WhatsApp. Confira o grupo antes de repetir.") from None
        finally:
            with self.lock:
                self.responses.pop(ident,None)


class WhatsApp(Alerts):
    def __init__(self,folder):
        super().__init__(folder)
        self.path=folder/"whatsapp.enc"
        self.bridge=Bridge(folder)

    def load(self):
        if self.config is None:
            self.config=(json.loads(camera_store.cipher().decrypt(self.path.read_bytes()))["routes"]
                         if self.path.exists() else [])
        return self.config

    def configured(self,route):
        return bool(route.get("account") and route.get("chat") and
                    (not self.bridge.account or route["account"] == self.bridge.account))

    def media_label(self,attempt):
        return "foto enviada"

    def deliver(self,route,text,photo,attempt=0):
        with self.bridge.lock:
            if self.bridge.account != route["account"] or route["chat"] not in self.bridge.groups:
                raise ValueError("Confira o vínculo do número e do grupo.")
        self.bridge.request("send",group=route["chat"],account=route["account"],text=text[:1000],
                            photo=base64.b64encode(photo).decode() if photo else None)

    def snapshot(self):
        with self.lock,self.bridge.lock:
            b=self.bridge
            return dict(state=b.state,qr=b.revision if b.qr else None,active=bool(b.process),
                groups=[dict(id=k,name=v) for k,v in b.groups.items()],
                routes=[dict(id=r["id"],name=r["name"],chat=r["chat"],ids=r["ids"],
                    enabled=r["enabled"],photos=r["photos"],offline=r["offline"],events=r["events"],
                    status=self.status.get(r["id"],""),matches=r["account"]==b.account and r["chat"] in b.groups)
                    for r in self.load()])

    def setup(self,body,ids):
        if not isinstance(body,dict):
            raise ValueError("Dados inválidos.")
        action=body.get("action")
        if action=="connect":
            self.bridge.start()
        elif action=="disconnect":
            with self.lock:
                self.store([dict(r,enabled=False) for r in self.load()])
                self.pending.clear()
                self.last.clear()
                self.status.clear()
            self.bridge.request("stop")
        elif action=="refresh":
            self.bridge.request("refresh")
        elif action=="delete":
            with self.lock:
                self.store([r for r in self.load() if r["id"]!=body.get("id")])
        elif action in ("save","test"):
            chat=body.get("chat")
            with self.bridge.lock:
                if not isinstance(chat,str) or chat not in self.bridge.groups:
                    raise ValueError("Escolha um grupo da conta conectada.")
                route=dict(account=self.bridge.account,chat=chat,name=self.bridge.groups[chat])
            if action=="test":
                self.deliver(route,"GLB Solutions · Teste de alertas",None)
            else:
                selected=body.get("ids")
                events=body.get("events")
                if not isinstance(selected,list) or not selected or any(type(i)!=int or i not in ids for i in selected):
                    raise ValueError("Selecione ao menos uma câmera válida.")
                if not isinstance(events,list) or any(k not in ("fall","person","vehicle","pool") for k in events):
                    raise ValueError("Tipos de alerta inválidos.")
                if not events and body.get("offline") is not True:
                    raise ValueError("Marque ao menos um tipo de alerta.")
                with self.lock:
                    routes=self.load()
                    existing=next((r for r in routes if r["chat"]==chat),None)
                    rid=existing["id"] if existing else secrets.token_hex(10)
                    route.update(id=rid,ids=selected,enabled=body.get("enabled") is True,
                                 photos=body.get("photos") is True,offline=body.get("offline") is True,
                                 events=events,all_events=True)
                    self.store([r for r in routes if r is not existing]+[route])
                    self.status.pop(rid,None)
        else:
            raise ValueError("Operação inválida.")
        return self.snapshot()
