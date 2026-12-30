"""Publish only explicitly submitted text to the project issue tracker."""
from http.client import HTTPSConnection, HTTPException
import json
import os
import re
import threading
import time

from flask import g, jsonify, request
import camera_store


def publish(token, category, title, message):
    conn = HTTPSConnection("api.github.com", timeout=12)
    try:
        content = json.dumps({"title": f"[{category}] {title}", "body": message})
        conn.request("POST", "/repos/GeorgeHPD/glb-solutions/issues", content,
                     {"User-Agent":"GLB-Solutions","Authorization":"Bearer "+token,
                      "Content-Type":"application/json","Accept":"application/vnd.github+json"})
        response = conn.getresponse()
        if response.status != 201:
            raise ValueError
        return int(json.loads(response.read(262144))["number"])
    finally:
        conn.close()


class Suggestions:
    def __init__(self, folder):
        self.path = folder / "github-issues.enc"
        self.lock = threading.Lock()
        self.last = {}

    def configure(self, token):
        with self.lock:
            if token == "":
                self.path.unlink(missing_ok=True)
                return
            if not isinstance(token,str) or not re.fullmatch(r"github_pat_[a-zA-Z0-9_]{30,240}",token):
                raise ValueError
            encrypted = camera_store.cipher(create=True).encrypt(token.encode())
            tmp = self.path.with_suffix(".tmp")
            with os.fdopen(os.open(tmp, os.O_CREAT|os.O_WRONLY|os.O_TRUNC,0o600),"wb") as out:
                out.write(encrypted)
            os.replace(tmp,self.path)

    def install(self, app):
        @app.route("/api/suggestions",methods=["GET","POST"])
        def suggestions():
            if request.method=="GET":
                return jsonify(ready=self.path.exists())
            body=request.get_json()
            if not isinstance(body,dict):
                return jsonify(error="Formulário inválido."),400
            if "token" in body:
                if not g.account[1]:
                    return jsonify(error="Apenas administradores."),403
                try:
                    self.configure(body["token"])
                except (OSError,ValueError,RuntimeError):
                    return jsonify(error="Confira o token de acesso específico e a chave local."),400
                return jsonify(ready=self.path.exists())
            kind=body.get("kind")
            title,message=body.get("title"),body.get("message")
            if (kind not in ("Sugestão","Erro") or body.get("confirmed") is not True or
                    not isinstance(title,str) or not isinstance(message,str) or
                    not 4<=len(title.strip())<=100 or not 10<=len(message.strip())<=3000):
                return jsonify(error="Confira o título, a descrição e a autorização de publicação."),400
            if re.search(r"github_pat_|gh[pousr]_|rtsp://|\b\d{6,}:\S{20,}|\b(?:\d{1,3}\.){3}\d{1,3}\b",
                         title+" "+message,re.I):
                return jsonify(error="Remova credenciais ou endereços de rede."),400
            with self.lock:
                now=time.monotonic()
                if now-self.last.get(g.account[0],-100)<60:
                    return jsonify(error="Aguarde um minuto entre envios."),429
                try:
                    token=camera_store.cipher().decrypt(self.path.read_bytes()).decode()
                except (OSError,RuntimeError,ValueError,camera_store.InvalidToken):
                    return jsonify(error="Peça ao administrador que configure a integração GitHub."),503
                self.last[g.account[0]]=now
            try:
                number=publish(token,kind,title.strip(),message.strip())
                return jsonify(number=number)
            except (OSError,HTTPException,KeyError,ValueError,TypeError):
                return jsonify(error="Não foi possível confirmar o envio. Confira o GitHub e as permissões antes de repetir."),502
