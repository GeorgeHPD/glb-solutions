import json
import heapq
import itertools
import os
import re
import secrets
import threading
import time
import urllib.request
from urllib.error import HTTPError
from http.client import HTTPException

import camera_store


def api(token, method, **params):
    try:
        photo = params.pop("photo", None)
        if photo:
            boundary = secrets.token_hex(20)
            fields = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                      for k, v in params.items()]
            field = "document" if method=="sendDocument" else "photo"
            fields.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="alert.jpg"\r\nContent-Type: image/jpeg\r\n\r\n')
            data = "".join(fields).encode() + photo + f"\r\n--{boundary}--\r\n".encode()
            mime = "multipart/form-data; boundary=" + boundary
        else:
            data, mime = json.dumps(params).encode(), "application/json"
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/{method}",
            data=data, headers={"Content-Type": mime})
        with urllib.request.urlopen(req, timeout=20 if photo else 8) as response:
            body = json.load(response)
            if body.get("ok"):
                return body["result"]
    except HTTPError as error:
        if error.code in (400,403) and method in ("sendPhoto","sendDocument"):
            raise ValueError("Telegram recusou a imagem. Confira o chat e a permissão para enviar mídia.") from None
        if error.code==429:
            raise ValueError("Limite temporário de envios do Telegram.") from None
    except (OSError, HTTPException, ValueError, KeyError):
        pass
    raise ValueError("Falha no Telegram. Confira a conexão, o token e o chat.")


class Alerts:
    def __init__(self, folder):
        self.path = folder / "telegram.enc"
        self.lock = threading.RLock()
        self.pending = []
        self.sequence = itertools.count()
        self.ready = threading.Condition(self.lock)
        self.running = False
        self.last = {}
        self.status = {}
        self.delivery = {}
        self.codes = {}
        self.config = None

    def load(self):
        if self.config is None:
            if self.path.exists():
                raw = json.loads(camera_store.cipher().decrypt(self.path.read_bytes()))
            else:
                raw = dict(enabled=os.getenv("TELEGRAM_ENABLED") == "1",
                           token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
                           chat=os.getenv("TELEGRAM_CHAT_ID", ""))
            if "routes" not in raw:
                # Existing destinations used every camera, including future ones.
                legacy = dict(raw, id="legacy", name="Principal", ids=None)
                raw = {"routes":[legacy] if raw["token"] or raw["chat"] else []}
            self.config = raw["routes"]
        return self.config

    def reserved_ids(self):
        with self.lock:
            return [i for r in self.load() for i in (r["ids"] or [])]

    def store(self, routes):
        encrypted = camera_store.cipher(create=True).encrypt(json.dumps({"routes":routes}).encode())
        tmp = self.path.with_suffix(".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
            out.write(encrypted)
        os.replace(tmp, self.path)
        self.config = routes

    def public(self):
        now = time.monotonic()
        self.codes = {k:v for k,v in self.codes.items() if v > now}
        code = "GLB-" + secrets.token_hex(6)
        self.codes[code] = now + 600
        return dict(code=code, routes=[
            dict(id=r["id"], name=r["name"], chat=r["chat"], enabled=r["enabled"],
                 photos=r.get("photos",False), offline=r.get("offline",False), saved=bool(r["token"]), ids=r["ids"], status=self.status.get(r["id"], ""),
                 falls_only=not r.get("all_events")) for r in self.load()])

    def setup(self, body=None, camera_ids=(), snapshot=None):
        with self.lock:
            routes = self.load()
            if body is None:
                return self.public()
            if not isinstance(body, dict):
                raise ValueError("Configuração inválida.")
            action = body.get("action")
            if action=="enable_photos":
                chosen=body.get("routes")
                if not isinstance(chosen,list) or not chosen or any(
                    not any(r["id"]==rid and r["enabled"] for r in routes) for rid in chosen):
                    raise ValueError("Confira os destinos ativos e tente de novo.")
                self.store([dict(r,photos=True) if r["id"] in chosen else r for r in routes])
                return self.public()
            rid = body.get("id","")
            old = next((r for r in routes if r["id"] == rid), None)
            if rid and not old:
                raise ValueError("Destino removido. Reabra Telegram.")
            if action == "delete" and old:
                self.store([r for r in routes if r is not old])
                self.status.pop(rid, None)
                return self.public()
            source = next((r for r in routes if r["id"] == body.get("reuse")), None)
            if body.get("reuse") and not source:
                raise ValueError("Bot indisponível. Reabra Telegram.")
            if "reuse" not in body:
                source = old
            token = str(body.get("token","")).strip() or (source["token"] if source else "")
            chat = str(body.get("chat","")).strip()
            if not re.fullmatch(r"\d+:[\w-]{20,150}", token, re.ASCII):
                raise ValueError("Confira o token do BotFather.")
            if action == "find":
                code = body.get("code")
                if not isinstance(code,str) or self.codes.get(code,0) <= time.monotonic():
                    raise ValueError("Reabra Telegram para gerar um código novo.")
            elif not re.fullmatch(r"-?[1-9][0-9]{0,19}", chat):
                raise ValueError("Localize o chat ou informe o ID numérico.")
            if action == "save":
                name = body.get("name","")
                if not isinstance(name,str) or not 1 <= len(name.strip()) <= 60:
                    raise ValueError("Dê um nome ao destino.")
                ids = body.get("ids")
                if ids is None and old and old["ids"] is None and body.get("include_future") is True:
                    pass
                elif (not isinstance(ids,list) or not ids or
                      any(type(i) is not int or i not in camera_ids for i in ids)):
                    raise ValueError("Selecione pelo menos uma câmera válida.")
                if any(r is not old and r["chat"] == chat and r["token"] == token for r in routes):
                    raise ValueError("Este bot e chat já estão cadastrados. Edite o destino existente.")
                new = dict(id=rid or secrets.token_hex(10), name=name.strip(), ids=ids,
                           enabled=body.get("enabled") is True, token=token, chat=chat,
                           photos=body.get("photos") is True, offline=body.get("offline") is True,
                           all_events=body.get("falls_only") is not True)
                self.store([new if r is old else r for r in routes] if old else routes+[new])
                self.status.pop(rid,None)
                return dict(self.public(), selected=new["id"])
        if action == "find":
            for update in reversed(api(token, "getUpdates", limit=100, timeout=0)):
                msg = update.get("channel_post") or update.get("message", {})
                if msg.get("forward_origin") or msg.get("is_automatic_forward"):
                    continue
                kind = body.get("kind")
                if kind and msg.get("chat", {}).get("type") not in {
                    "group": ("group", "supergroup"), "channel": ("channel",), "private": ("private",)
                }.get(kind, ()):
                    continue
                text = msg.get("text","").strip()
                if text == code or re.fullmatch(r"/vincular@\w+\s+" + re.escape(code), text):
                    with self.lock:
                        if self.codes.pop(code,0) > time.monotonic():
                            return dict(chat=str(msg["chat"]["id"]), code=self.public()["code"])
            raise ValueError("Confira o tipo de destino e envie o código como nova mensagem. Se o bot usa webhook, informe o ID numérico.")
        if action == "test_photo":
            if not snapshot or body.get("photos") is not True:
                raise ValueError("Ative Anexar foto e selecione uma câmera ao vivo.")
            api(token,"sendPhoto",chat_id=chat,photo=snapshot,caption="GLB Solutions · Teste de foto")
            return dict(ok=True)
        if action == "test":
            api(token, "sendMessage", chat_id=chat, text="GLB Solutions · Teste de alertas")
            return dict(ok=True)
        raise ValueError("Operação inválida.")

    def configured(self, route):
        return bool(route["token"] and route["chat"])

    def deliver(self, route, text, photo, attempt=0):
        if photo:
            api(route["token"], "sendDocument" if attempt==2 else "sendPhoto", chat_id=route["chat"], caption=text[:1024], photo=photo)
        else:
            api(route["token"], "sendMessage", chat_id=route["chat"], text=text[:4096])

    def report(self, event, route, text):
        key = event.get("alert_id")
        if key:
            self.delivery.setdefault(key,{})[route["id"] if route else ""] = text
            while len(self.delivery)>200:
                self.delivery.pop(next(iter(self.delivery)))

    def summary(self,key):
        with self.lock:
            return " · ".join(dict.fromkeys(self.delivery.get(key,{}).values()))

    def dispatch(self, event, photo=None, connection=False):
        if event["simulation"] or not (event["alarm"] or connection):
            return
        with self.lock:
            try:
                routes = self.load()
            except (OSError, ValueError, RuntimeError, camera_store.InvalidToken):
                self.report(event,None,"Configuração indisponível")
                return
            now = time.monotonic()
            self.last = {k:v for k,v in self.last.items() if now-v < 30}
            targets = []
            for r in routes:
                if not r["enabled"] or not self.configured(r):
                    continue
                if r["ids"] is not None and event["id"] not in r["ids"]:
                    continue
                if connection:
                    if not r.get("offline"):
                        continue
                elif "events" in r and event.get("kind") not in r["events"]:
                    continue
                elif not r.get("all_events") and event["message"] not in ("Possível queda","Possível queda · IA local"):
                    continue
                key = (r["id"],event["id"],event.get("channel"),event.get("alert_id") or event["message"])
                if key not in self.last or event["message"] == "Possível queda":
                    targets.append((key,r))
            if not targets:
                self.report(event,None,"Sem destino ativo para esta câmera e ocorrência")
                return
            for key, route in targets:
                snapshot = photo if route.get("photos") and not connection else None
                if self.enqueue(route, event, snapshot, 0):
                    self.last[key] = now

    def enqueue(self, route, event, photo, attempt):
        # Called under self.lock. One ordered queue, no sleeping camera threads.
        if len(self.pending) >= 96:
            self.status[route["id"]] = "Fila cheia. Um alerta não foi enviado."
            self.report(event,route,"Fila cheia")
            return False
        due = time.monotonic() + (0, 5, 20, 60)[attempt]
        heapq.heappush(self.pending, (due, next(self.sequence), route, event, photo, attempt))
        self.status[route["id"]] = "Na fila" if not attempt else "Falha temporária. Nova tentativa agendada."
        self.report(event,route,route["name"]+" · "+self.status[route["id"]] if route.get("name") else self.status[route["id"]])
        if not self.running:
            self.running = True
            threading.Thread(target=self.run, daemon=True).start()
        self.ready.notify()
        return True

    def run(self):
        while True:
            with self.ready:
                if not self.pending:
                    self.running = False
                    return
                delay = self.pending[0][0] - time.monotonic()
                if delay > 0:
                    self.ready.wait(delay)
                    continue
                job = heapq.heappop(self.pending)
            self.send(*job[2:])

    def media_label(self,attempt):
        return "imagem como arquivo" if attempt==2 else "foto enviada"

    def send(self, route, event, photo, attempt):
        with self.lock:
            if not any(item is route for item in self.config):
                self.report(event,route,"Destino alterado antes do envio")
                return
        channel = f' · Canal {event["channel"]}' if "channel" in event else ""
        text = f'GLB Solutions · {event["camera"]}{channel}\n{event["message"]}\n{event["time"]}'
        try:
            self.deliver(route, text, photo if attempt < 3 else None, attempt)
            status = "Alerta enviado em " + event["time"]
            if photo and attempt == 3:
                status += " (falha na imagem, somente texto)"
            elif photo:
                status += " · " + self.media_label(attempt)
            elif event["alarm"]:
                status += " · imagem indisponível" if route.get("photos") else " · foto desativada neste destino"
        except ValueError as error:
            with self.lock:
                if attempt < 3 and any(item is route for item in self.config):
                    self.enqueue(route,event,photo,attempt+1)
                    return
            status = "Falha após 4 tentativas · " + event["time"] + " · " + str(error)
        with self.lock:
            if any(item is route for item in self.config):
                self.status[route["id"]] = status
                self.report(event,route,route.get("name","Destino")+" · "+status)
