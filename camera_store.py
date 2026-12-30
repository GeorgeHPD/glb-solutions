"""Keep the key outside the project, including when the project is synced."""
import json
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


def key_path():
    return Path.home() / ".config" / "monitoramento-inteligente" / "cameras.key"


def cipher(create=False):
    path = key_path()
    if not path.exists():
        if not create:
            raise RuntimeError("Restaure a chave do usuário do serviço antes de abrir as câmeras.")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
            out.write(Fernet.generate_key())
            out.flush()
            os.fsync(out.fileno())
    return Fernet(path.read_bytes())


def load(path):
    cameras = json.loads(path.read_text(encoding="utf-8"))
    migrate = False
    for camera in cameras:
        if "encrypted_password" in camera:
            encrypted = camera.pop("encrypted_password")
            try:
                camera["password"] = cipher().decrypt(encrypted.encode()).decode()
            except InvalidToken:
                raise RuntimeError("Chave incompatível com as câmeras. Restaure a chave original.") from None
        elif camera.get("password"):
            migrate = True
    return cameras, migrate


def store(path, cameras):
    records = []
    for camera in cameras:
        record = camera.copy()
        if record.get("password"):
            value = record.pop("password").encode()
            box = cipher(create=True)
            token = box.encrypt(value)
            if box.decrypt(token) != value:
                raise RuntimeError("Falha ao verificar a senha da câmera.")
            record["encrypted_password"] = token.decode()
        records.append(record)
    temporary = path.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(records, output, ensure_ascii=False, indent=2)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, path)
