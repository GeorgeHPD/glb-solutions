"""Leitura local de placas em recortes de veículos. Sem envio de imagens."""
from contextlib import closing
import hashlib
import os
import queue
import re
import sqlite3
import threading
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

MODELS = [
    ("open-image-models/releases/download/assets/yolo-v9-t-384-license-plates-end2end.onnx",
     "888397b96d761c89db40bc9c305838e8652660f5e282c2cadebbe8d2951a77a8"),
    ("fast-plate-ocr/releases/download/arg-plates/cct_s_v2_global.onnx",
     "384bbbd2cea3ef54761d3df70822ef3a349ee1a112aeafddbe0e3ba06bc6e47b"),
]


def models(folder):
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    result = []
    for part, digest in MODELS:
        path = folder / Path(part).name
        if not path.exists():
            with urllib.request.urlopen("https://github.com/ankandrew/" + part, timeout=45) as response:
                data = response.read()
        else:
            data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Modelo de placas inválido")
        if not path.exists():
            path.write_bytes(data)
        result.append(ort.InferenceSession(data, options, providers=["CPUExecutionProvider"]))
    return result


def decode(scores):
    text = "".join("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_"[i] for i in scores.argmax(axis=1)).strip("_")
    if re.fullmatch("[A-Z]{3}[0-9][A-Z0-9][0-9]{2}", text) and scores.max(axis=1).mean() >= .88:
        return text


def recognize(pair, crop):
    detector, ocr = pair
    h, w = crop.shape[:2]
    scale = 384 / max(h, w)
    image = cv2.resize(crop, (round(w * scale), round(h * scale)))
    y, x = (384 - image.shape[0]) // 2, (384 - image.shape[1]) // 2
    canvas = np.full((384, 384, 3), 114, np.uint8)
    canvas[y:y + image.shape[0], x:x + image.shape[1]] = image
    blob = cv2.dnn.blobFromImage(canvas, 1/255, swapRB=True)
    rows = detector.run(None, {"images": blob})[0]
    for row in sorted(rows, key=lambda r: -r[6]):
        if row[6] < .55:
            break
        a, b, c, d = np.rint((row[1:5] - [x, y, x, y]) / scale).astype(int)
        patch = crop[max(0,b):max(0,d), max(0,a):max(0,c)]
        if patch.shape[1] < 42 or patch.shape[0] < 12:
            continue
        rgb = cv2.cvtColor(cv2.resize(patch, (128, 64)), cv2.COLOR_BGR2RGB)
        return decode(ocr.run(["plate"], {"input": rgb[None]})[0][0])


class Registry:
    def __init__(self, folder):
        self.folder = folder
        self.db = folder / "vehicles.sqlite"
        self.jobs = queue.Queue(8)
        self.state = "Aguardando veículo"
        self.thread = None
        self.lock = threading.Lock()
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT, stamp REAL, camera INTEGER,
                name TEXT, channel INTEGER, kind TEXT, activity TEXT, plate TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS visits_camera ON visits(camera,channel,id)")
            db.execute("CREATE TABLE IF NOT EXISTS vehicle_names(plate TEXT PRIMARY KEY, description TEXT NOT NULL)")
        self.cleanup()

    def cleanup(self):
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            db.execute("DELETE FROM visits WHERE stamp < ?", (time.time() - 30*86400,))
            db.execute("DELETE FROM vehicle_names WHERE plate NOT IN (SELECT plate FROM visits WHERE plate IS NOT NULL)")
        self.cleaned = time.monotonic()

    def add(self, camera, kind, activity):
        if time.monotonic() - self.cleaned > 3600:
            self.cleanup()
        channel = camera.get("channel") if camera["type"] == "intelbras" else None
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            return db.execute("INSERT INTO visits VALUES(NULL,?,?,?,?,?,?,NULL)",
                              (time.time(), camera["id"], camera["name"], channel, kind, activity)).lastrowid

    def name_vehicle(self, plate, description):
        if not isinstance(plate, str) or not re.fullmatch("[A-Z]{3}[0-9][A-Z0-9][0-9]{2}", plate):
            raise ValueError("Placa inválida.")
        if not isinstance(description, str) or len(description.strip()) > 60:
            raise ValueError("Use até 60 caracteres.")
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            if not description.strip():
                db.execute("DELETE FROM vehicle_names WHERE plate=?", (plate,))
            elif not db.execute("""INSERT OR REPLACE INTO vehicle_names
                    SELECT ?, ? WHERE EXISTS (SELECT 1 FROM visits WHERE plate=?)""",
                    (plate, description.strip(), plate)).rowcount:
                raise ValueError("Placa sem registro.")

    def page(self, before, camera_id, channel):
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute(
                """SELECT v.*, n.description FROM visits v LEFT JOIN vehicle_names n ON v.plate=n.plate
                   WHERE v.camera=? AND v.channel IS ? AND v.id < ? AND v.stamp >= ? ORDER BY v.id DESC LIMIT 31""",
                (camera_id, channel, before, time.time()-30*86400))]

    def submit(self, visit, crop):
        with self.lock:
            if self.thread is None:
                self.thread = threading.Thread(target=self.run, daemon=True)
                self.thread.start()
        try:
            self.jobs.put_nowait((visit, crop.copy()))
        except queue.Full:
            pass

    def run(self):
        pair = None
        votes = {}
        retry = 0
        while True:
            visit, crop = self.jobs.get()
            try:
                if time.monotonic() < retry:
                    continue
                if pair is None:
                    self.state = "Carregando leitor"
                    pair = models(self.folder)
                plate = recognize(pair, crop)
                self.state = "Leitor ativo"
                if plate:
                    if votes.get(visit) == plate:
                        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
                            db.execute("UPDATE visits SET plate=? WHERE id=? AND plate IS NULL", (plate, visit))
                    votes[visit] = plate
                    if len(votes) > 100:
                        votes.pop(next(iter(votes)))
            except Exception:
                self.state = "Leitor indisponível"
                retry = time.monotonic() + 60
            finally:
                del crop


if __name__ == "__main__":
    folder = Path(os.getenv("MONITOR_DATA", "data"))
    folder.mkdir(parents=True, exist_ok=True)
    models(folder)
