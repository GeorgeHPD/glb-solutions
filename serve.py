"""Unprivileged systemd entrypoint. Keep data and the active release separate."""
import logging
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import time
import urllib.request
from urllib.error import HTTPError

from updates import REPO, ROOT, latest, number, write

DATA = Path(os.environ.get("MONITOR_DATA", ROOT/"data"))
DEPLOY = ROOT/".deploy"
ACTIVE = DEPLOY/"active"
REQUEST = DATA/"update-request"
STATUS = DATA/"update-status"


def prepare(version, current):
    if number(version) <= number((current/"VERSION").read_text().strip()) or version != latest():
        raise ValueError("Versão inesperada")
    write(STATUS,"Baixando versão "+version+" do GitHub…")
    dest = Path(tempfile.mkdtemp(prefix="v"+version+"-",dir=DEPLOY))
    url = "https://github.com/"+REPO+".git"
    tag = "refs/tags/v"+version
    env = dict(os.environ,GIT_TERMINAL_PROMPT="0",GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull,PIP_NO_INPUT="1")
    for key in ("MONITOR_DOMAIN","MONITOR_LAN","GLB_MANAGED","MONITOR_DATA"):
        env.pop(key,None)

    def run(*args, timeout=120):
        subprocess.run(args,cwd=dest,env=env,check=True,timeout=timeout)

    run("git","init","-q")
    run("git","remote","add","origin",url)
    run("git","fetch","--depth=1","origin",tag+":"+tag)
    run("git","checkout","--detach",tag)
    if (dest/"VERSION").read_text().strip()!=version:
        raise ValueError("Tag e versão não conferem")
    write(STATUS,"Preparando dependências e executando testes…")
    run("bash","prepare.sh",timeout=1800)
    return dest


def launch(folder):
    return subprocess.Popen([str(folder/".venv/bin/gunicorn"),"-c","gunicorn.conf.py","app:app"],
                            cwd=folder,env=dict(os.environ,GLB_MANAGED="1",MONITOR_DATA=str(DATA)))


def ready(proc):
    tls = bool(os.getenv("MONITOR_LAN"))
    ctx = ssl.create_default_context(cafile=str(DATA/"server.pem")) if tls else None
    url = ("https" if tls else "http")+"://127.0.0.1:8766/api/status"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                          urllib.request.HTTPSHandler(context=ctx))
    for _ in range(40):
        if proc.poll() is not None:
            return False
        try:
            with opener.open(url,timeout=2):
                return False
        except HTTPError as error:
            if error.code == 401:
                return True
        except OSError:
            pass
        time.sleep(1)
    return False


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=20)


def main():
    if os.geteuid()==0:
        raise RuntimeError("Execute o serviço sem privilégios de root.")
    DEPLOY.mkdir(mode=0o700,exist_ok=True)
    current = ACTIVE.resolve(strict=True) if ACTIVE.exists() else ROOT
    if current != ROOT and current.parent != DEPLOY:
        raise ValueError("Diretório ativo inválido")
    if REQUEST.exists():
        REQUEST.unlink()
        write(STATUS,"Atualização interrompida. Confira a versão instalada.")
    proc = launch(current)
    while proc.poll() is None:
        time.sleep(2)
        if not REQUEST.exists():
            continue
        try:
            candidate = prepare(REQUEST.read_text().strip(),current)
            write(STATUS,"Reiniciando o serviço. Entre novamente em instantes.")
            stop(proc)
            proc = launch(candidate)
            if not ready(proc):
                raise RuntimeError("Falha no teste de inicialização")
            tmp = DEPLOY/"next"
            tmp.unlink(missing_ok=True)
            tmp.symlink_to(candidate,target_is_directory=True)
            tmp.replace(ACTIVE)
            current = candidate
            write(STATUS,"Atualização instalada.")
        except Exception:
            logging.exception("Falha na atualização")
            if proc.poll() is not None or Path(os.readlink(f"/proc/{proc.pid}/cwd")) != current:
                stop(proc)
                proc = launch(current)
            write(STATUS,"Falha na atualização. Verifique o diário do serviço.")
        finally:
            REQUEST.unlink(missing_ok=True)
    raise SystemExit(proc.returncode or 1)


if __name__=="__main__":
    main()
