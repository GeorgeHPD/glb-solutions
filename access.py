"""Local accounts and revocable sessions for the single monitoring process."""
from collections import deque
from contextlib import closing
import ipaddress
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time

from flask import abort, g, jsonify, redirect, render_template, request
from werkzeug.security import check_password_hash, generate_password_hash

LIFETIME = 12 * 3600
LOCAL = ("localhost", "127.0.0.1")
COOKIE = "monitor_session"


class Accounts:
    def __init__(self, folder):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = folder / "accounts.sqlite"
        self.sessions = {}
        self.lock = threading.RLock()
        self.attempts = deque()
        self.dummy = generate_password_hash(secrets.token_urlsafe(32))
        with self.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, digest TEXT, admin INTEGER)")
        if os.name == "posix":
            self.path.chmod(0o600)

    def db(self):
        return closing(sqlite3.connect(self.path, isolation_level=None))

    def initialized(self):
        with self.db() as db:
            return bool(db.execute("SELECT 1 FROM users WHERE admin=1").fetchone())

    def create(self, name, password, admin=False, *, managed=False):
        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{3,40}", name):
            raise ValueError("Use de 3 a 40 letras sem acentos, números, ponto, hífen ou sublinhado.")
        if not isinstance(password, str) or not 8 <= len(password.strip()) <= 128:
            raise ValueError("Use uma senha de 8 a 128 caracteres.")
        digest = generate_password_hash(password)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if admin and not managed and db.execute("SELECT 1 FROM users WHERE admin=1").fetchone():
                raise ValueError("Administrador já configurado.")
            try:
                db.execute("INSERT INTO users VALUES(?,?,?)", (name.lower(), digest, int(admin)))
            except sqlite3.IntegrityError:
                raise ValueError("Usuário já cadastrado.") from None
            db.commit()

    def allowed(self, address):
        now = time.monotonic()
        with self.lock:
            while self.attempts and now-self.attempts[0][0] >= 60:
                self.attempts.popleft()
            if len(self.attempts) >= 40 or sum(a == address for _,a in self.attempts) >= 6:
                return False
            self.attempts.append((now,address))
            return True

    def login(self, name, password):
        name = name.lower()
        with self.db() as db:
            row = db.execute("SELECT digest, admin FROM users WHERE name=?", (name,)).fetchone()
        if not check_password_hash(row[0] if row else self.dummy, password) or not row:
            return None
        token = secrets.token_urlsafe(32)
        with self.lock, self.db() as db:
            if not db.execute("SELECT 1 FROM users WHERE name=? AND digest=? AND admin=?", (name,row[0],row[1])).fetchone():
                return None
            now = time.monotonic()
            self.sessions = {k:v for k,v in self.sessions.items() if v[2] > now}
            current = [key for key,value in self.sessions.items() if value[0] == name]
            for key in current[:-3]:
                self.sessions.pop(key)
            self.sessions[token] = (name, bool(row[1]), now+LIFETIME, secrets.token_urlsafe(32))
        return token

    def lookup(self, token):
        with self.lock:
            session = self.sessions.get(token)
            if session and session[2] > time.monotonic():
                return session
            self.sessions.pop(token, None)

    def assign_role(self, actor, name, admin):
        if actor == name or type(admin) is not bool:
            raise ValueError("Não é possível mudar o próprio perfil ou usar um perfil inválido.")
        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM users WHERE name=? AND admin=1",(actor,)).fetchone():
                raise ValueError("Acesso administrativo necessário.")
            if not db.execute("UPDATE users SET admin=? WHERE name=?",(int(admin),name)).rowcount:
                raise ValueError("Usuário não encontrado.")
            db.commit()
            self.sessions = {k:v for k,v in self.sessions.items() if v[0] != name}

    def revoke(self, name):
        with self.lock, self.db() as db:
            db.execute("DELETE FROM users WHERE name=? AND admin=0", (name,))
            if db.execute("SELECT 1 FROM users WHERE name=?", (name,)).fetchone():
                raise ValueError("Não é possível remover o administrador.")
            self.sessions = {k:v for k,v in self.sessions.items() if v[0] != name}


def private_ipv4(value):
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))


def install(app, folder):
    users = Accounts(folder)
    lan = os.getenv("MONITOR_LAN","")
    if lan and not private_ipv4(lan):
        raise RuntimeError("MONITOR_LAN deve ser um IPv4 de rede privada.")
    domain = os.getenv("MONITOR_DOMAIN", "").lower().strip()
    if domain and not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", domain):
        raise RuntimeError("Confira MONITOR_DOMAIN.")
    app.config["TRUSTED_HOSTS"] = list(LOCAL) + ([domain] if domain else []) + ([lan] if lan else [])

    @app.after_request
    def protect(response):
        response.headers.update({
            "Cache-Control": "private, no-store",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
                                       "base-uri 'none'; form-action 'self'; style-src 'self' 'unsafe-inline'",
        })
        return response

    @app.before_request
    def authorize():
        host = request.host.split(":")[0].lower()
        direct = not any(
            key in request.headers for key in ("Forwarded","X-Forwarded-For","X-Forwarded-Proto","X-Forwarded-Host"))
        g.local = host in LOCAL and request.remote_addr in ("127.0.0.1","::1") and direct
        g.lan = bool(lan and direct and host == lan and request.is_secure and private_ipv4(request.remote_addr))
        if not g.local and not g.lan and not (domain and host == domain and request.remote_addr == "127.0.0.1"
                                and request.headers.get("X-Forwarded-Proto") == "https"):
            abort(403)
        if request.method == "POST":
            expected = (request.scheme if g.local else "https") + "://" + request.host
            if request.headers.get("Origin") != expected:
                abort(403)
        if request.endpoint in ("login","static"):
            return
        g.token = request.cookies.get(COOKIE)
        g.account = users.lookup(g.token)
        if not g.account:
            return redirect("/login") if request.path == "/" else (jsonify(error="Entre novamente."),401)
        if request.method == "POST":
            if not request.is_json:
                return jsonify(error="JSON necessário"),415
            if not secrets.compare_digest(request.headers.get("X-CSRF-Token","").encode(),g.account[3].encode()):
                abort(403)
        if not g.account[1] and request.endpoint not in ("home","status","vehicles","stream","listen","logout","suggestions"):
            return jsonify(error="Apenas administradores."),403

    @app.route("/login", methods=["GET","POST"])
    def login():
        setup = not users.initialized()
        if setup and not (g.local or g.lan):
            return "Configure o administrador no servidor.",403
        error = None
        code = 200
        if request.method == "POST":
            if request.content_length and request.content_length > 4096:
                abort(413)
            address = request.headers.get("X-Forwarded-For","").split(",")[-1].strip() or request.remote_addr
            if not users.allowed(address):
                error,code = "Muitas tentativas. Aguarde um minuto.",429
            else:
                name = request.form.get("name","").strip()
                password = request.form.get("password","")
                try:
                    if setup:
                        if g.lan:
                            path = folder / "setup-code"
                            expected = path.read_bytes().strip() if path.is_file() else b""
                            supplied = request.form.get("code","").strip().encode()
                            if not expected or not secrets.compare_digest(supplied,expected):
                                raise ValueError("Confira o código exibido no fim da instalação.")
                        if request.form.get("confirm") != password:
                            raise ValueError("As senhas precisam coincidir.")
                        users.create(name,password,True)
                        (folder / "setup-code").unlink(missing_ok=True)
                    token = users.login(name,password)
                    if token:
                        response = redirect("/?welcome=1")
                        response.set_cookie(COOKIE,token,httponly=True,secure=request.is_secure or not g.local,
                                            samesite="Strict",max_age=LIFETIME)
                        return response
                    error,code = "Usuário ou senha inválidos.",401
                except ValueError as exc:
                    error,code = str(exc),400
        return render_template("login.html",setup=setup,lan=g.lan,error=error),code

    @app.post("/logout")
    def logout():
        with users.lock:
            users.sessions.pop(g.token,None)
        response = jsonify(ok=True)
        response.delete_cookie(COOKIE)
        return response

    @app.route("/api/users",methods=["GET","POST"])
    def manage_users():
        if request.method == "POST":
            body = request.get_json()
            if not isinstance(body,dict) or not isinstance(body.get("name"),str):
                abort(400)
            try:
                if body.get("remove") is True:
                    users.revoke(body["name"].lower())
                else:
                    admin = body.get("admin",False)
                    if type(admin) is not bool:
                        raise ValueError("Perfil inválido.")
                    if body.get("change_role") is True:
                        users.assign_role(g.account[0],body["name"].lower(),admin)
                    else:
                        users.create(body["name"],body.get("password"),admin,managed=True)
            except ValueError as exc:
                return jsonify(error=str(exc)),400
        with users.db() as db:
            return jsonify(users=[{"name":name,"admin":bool(admin)} for name,admin in
                                  db.execute("SELECT name, admin FROM users ORDER BY admin DESC, name")])

    return users
