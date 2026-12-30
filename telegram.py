import json
import os
import re
import secrets
import threading
import time
import urllib.request
from http.client import HTTPException

import camera_store


def api(token, method, **params):
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/{method}",
            data=json.dumps(params).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as response:
            body = json.load(response)
            if body.get("ok"):
                return body["result"]
    except (OSError, HTTPException, ValueError, KeyError):
        pass
    raise ValueError("Falha no Telegram. Confira a conexão, o token e o chat.")


class Alerts:
    def __init__(self, folder):
        self.path = folder / "telegram.enc"
        self.lock = threading.RLock()
        self.slots = threading.BoundedSemaphore(3)
        self.last = {}
        self.status = {}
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
                 saved=bool(r["token"]), ids=r["ids"], status=self.status.get(r["id"], ""),
                 falls_only=not r.get("all_events")) for r in self.load()])

    def setup(self, body=None, camera_ids=()):
        with self.lock:
            routes = self.load()
            if body is None:
                return self.public()
            if not isinstance(body, dict):
                raise ValueError("Configuração inválida.")
            action = body.get("action")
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
        if action == "test":
            api(token, "sendMessage", chat_id=chat, text="GLB Solutions · Teste de alertas")
            return dict(ok=True)
        raise ValueError("Operação inválida.")

    def dispatch(self, event):
        if event["simulation"] or not event["alarm"]:
            return
        with self.lock:
            try:
                routes = self.load()
            except (OSError, ValueError, RuntimeError, camera_store.InvalidToken):
                return
            now = time.monotonic()
            self.last = {k:v for k,v in self.last.items() if now-v < 30}
            targets = []
            for r in routes:
                if not r["enabled"] or not r["token"] or not r["chat"]:
                    continue
                if r["ids"] is not None and event["id"] not in r["ids"]:
                    continue
                if not r.get("all_events") and event["message"] != "Possível queda":
                    continue
                key = (r["id"],event["id"],event.get("channel"),event["message"])
                if key not in self.last:
                    targets.append((key,r))
            if not targets:
                return
            if not self.slots.acquire(False):
                for _,r in targets:
                    self.status[r["id"]] = "Telegram ocupado. Um alerta não foi enviado."
                return
            self.last.update((key,now) for key,_ in targets)
            threading.Thread(target=self.send, args=(targets,event), daemon=True).start()

    def send(self, targets, event):
        channel = f' · Canal {event["channel"]}' if "channel" in event else ""
        text = f'GLB Solutions · {event["camera"]}{channel}\n{event["message"]}\n{event["time"]}'
        try:
            for _,r in targets:
                with self.lock:
                    if not any(item is r for item in self.config):
                        continue
                try:
                    api(r["token"], "sendMessage", chat_id=r["chat"], text=text)
                    status = "Último alerta enviado em " + event["time"]
                except ValueError:
                    status = "Falha no envio do alerta de " + event["time"]
                with self.lock:
                    if any(item is r for item in self.config):
                        self.status[r["id"]] = status
        finally:
            self.slots.release()
