"""Local history of vehicle movements and estimated visual descriptions."""
from contextlib import closing
import sqlite3
import time


class Registry:
    def __init__(self, folder):
        self.folder = folder
        self.db = folder / "vehicles.sqlite"
        self.state = ""
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT, stamp REAL, camera INTEGER,
                name TEXT, channel INTEGER, kind TEXT, activity TEXT, estimate TEXT)""")
            if not any(row[1]=="estimate" for row in db.execute("PRAGMA table_info(visits)")):
                db.execute("ALTER TABLE visits ADD COLUMN estimate TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS visits_camera ON visits(camera,channel,id)")

        self.cleanup()

    def cleanup(self):
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            db.execute("DELETE FROM visits WHERE stamp < ?", (time.time() - 30*86400,))

        self.cleaned = time.monotonic()

    def add(self, camera, kind, activity):
        if time.monotonic() - self.cleaned > 3600:
            self.cleanup()
        channel = camera.get("channel") if camera["type"] == "intelbras" else None
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            return db.execute("INSERT INTO visits(stamp,camera,name,channel,kind,activity) VALUES(?,?,?,?,?,?)",
                              (time.time(), camera["id"], camera["name"], channel, kind, activity)).lastrowid

    def estimate(self, visit, text):
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            db.execute("UPDATE visits SET estimate=? WHERE id=?", (text,visit))

    def page(self, before, camera_id, channel):
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute(
                """SELECT v.id,v.stamp,v.camera,v.name,v.channel,v.kind,v.activity,v.estimate FROM visits v
                   WHERE v.camera=? AND v.channel IS ? AND v.id < ? AND v.stamp >= ? ORDER BY v.id DESC LIMIT 31""",
                (camera_id, channel, before, time.time()-30*86400))]
