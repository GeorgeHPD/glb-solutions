"""Smoke test confined to the disposable GitHub-hosted Ubuntu runner."""
import http.cookiejar
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import time
import urllib.parse
import urllib.request

if os.getenv("GITHUB_ACTIONS") != "true" or Path("VERSION").read_text().strip() != "1.0.0":
    raise SystemExit("Use the disposable CI installation only")

ip = json.loads(subprocess.check_output(["ip","-j","route","get","1.1.1.1"]))[0]["prefsrc"]
base = f"https://{ip}:8766"
ctx = ssl.create_default_context(cafile="data/server.pem")
client = urllib.request.build_opener(urllib.request.ProxyHandler({}),
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
    urllib.request.HTTPSHandler(context=ctx))


def fetch(path, body=None, headers=None):
    req = urllib.request.Request(base+path, data=body, headers={"Origin":base, **(headers or {})})
    with client.open(req,timeout=20) as reply:
        return reply.read().decode()


password = secrets.token_urlsafe(32)
login = dict(name="ci_admin",password=password)
def sign_in(**extra):
    return fetch("/login",urllib.parse.urlencode(dict(login,**extra)).encode())

page = sign_in(code=Path("data/setup-code").read_text(),confirm=password)
assert not Path("data/setup-code").exists()
csrf = re.search(r'data-csrf="([^"]+)"',page).group(1)
result = json.loads(fetch("/api/updates"))
assert result["managed"] and result["available"] and result["current"]=="1.0.0"
version = result["latest"]
print("Instalando versão oficial",version,flush=True)
response = fetch("/api/updates",json.dumps({"version":version}).encode(),
                 {"Content-Type":"application/json","X-CSRF-Token":csrf})
assert json.loads(response)["busy"]
for _ in range(240):
    if not Path("data/update-request").exists():
        break
    time.sleep(3)
assert Path(".deploy/active/VERSION").read_text().strip()==version
page=sign_in()
assert "data-csrf=" in page and "fall-trace" not in page and 'id="listen"' in page
assert all(e["id"]==1 for e in json.loads(fetch("/api/status?camera=1"))["events"])
status = json.loads(fetch("/api/updates?status=1"))
assert status["current"]==version and not status["busy"]
print("Atualização concluída. Conta preservada.")
