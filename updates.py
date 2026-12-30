"""Only stable GitHub releases from the official repository are eligible."""
import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path
from http.client import HTTPException

REPO = "GeorgeHPD/glb-solutions"
ROOT = Path(__file__).resolve().parent
VERSION = (ROOT / "VERSION").read_text().strip()
LOCK = threading.Lock()
CACHE = None


def number(version):
    if not isinstance(version,str) or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}",version):
        raise ValueError("Versão inválida")
    return tuple(map(int,version.split(".")))


def github(endpoint):
    req = urllib.request.Request("https://api.github.com/repos/"+REPO+"/"+endpoint,
                                 headers={"User-Agent":"GLB-Solutions/"+VERSION,
                                          "Accept":"application/vnd.github+json"})
    with urllib.request.urlopen(req,timeout=8) as response:
        if response.url != req.full_url:
            raise ValueError("Endereço alterado")
        return json.loads(response.read(1048576))


def latest():
    release = github("releases/latest")
    tag = release["tag_name"]
    if release["draft"] or release["prerelease"] or not tag.startswith("v"):
        raise ValueError("Versão inválida")
    number(tag[1:])
    return tag[1:]


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(value, encoding="utf-8")
    tmp.replace(path)


def install(app):
    from flask import request, jsonify, g

    @app.route("/api/updates",methods=["GET","POST"])
    def updates():
        global CACHE
        if not g.account[1]:
            return jsonify(error="Apenas administradores."),403
        managed = os.getenv("GLB_MANAGED") == "1"
        folder = Path(os.getenv("MONITOR_DATA","data"))
        marker = folder / "update-request"
        status = folder / "update-status"
        with LOCK:
            busy = managed and marker.exists()
            result = dict(current=VERSION, managed=managed, busy=busy,
                          status=status.read_text(encoding="utf-8") if managed and status.exists() else "")
            if request.args.get("status") == "1" and request.method == "GET":
                return jsonify(result)
            if busy:
                return jsonify(result)
            try:
                fresh = request.method == "POST" or request.args.get("force")=="1"
                if fresh or not CACHE or time.monotonic()-CACHE[0]>=100:
                    CACHE = (time.monotonic(), latest())
                version = CACHE[1]
                available = number(version)>number(VERSION)
                result.update(latest=version,available=available)
                if request.method == "POST":
                    body = request.get_json()
                    if not managed:
                        return jsonify(error="Requer o instalador do Ubuntu."),409
                    if not available or not isinstance(body,dict) or body.get("version")!=version:
                        return jsonify(error="Confira novamente a versão disponível."),409
                    write(status,"Preparando atualização…")
                    write(marker,version)
                    result.update(busy=True,status="Preparando atualização…")
                return jsonify(result)
            except (OSError,ValueError,KeyError,TypeError,AttributeError,HTTPException):
                return jsonify(**result,error="Não foi possível consultar ou preparar a atualização."),503
