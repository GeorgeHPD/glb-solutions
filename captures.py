"""Encrypted, bounded archive of real visual alerts. Metadata lives in events.json."""
import os
import re
import threading
import time
from pathlib import Path

import camera_store

TTL = 24*3600


class Archive:
    def __init__(self, folder):
        self.folder = Path(folder)/"captures"
        self.lock = threading.RLock()
        self.cleaner = None

    def store(self, key, photo):
        with self.lock:
            self.folder.mkdir(mode=0o700, exist_ok=True)
            encrypted = camera_store.cipher(create=True).encrypt(photo)
            path = self.folder/(key+".enc")
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
                f.write(encrypted)

    def read(self, event):
        key = event.get("capture","")
        if not re.fullmatch("[0-9a-f]{32}",key) or event.get("expires",0)<=time.time():
            return None
        with self.lock:
            try:
                data=(self.folder/(key+".enc")).read_bytes()
                return camera_store.cipher().decrypt(data,ttl=TTL)
            except (OSError,RuntimeError,ValueError,camera_store.InvalidToken):
                return None

    def prune(self,events):
        with self.lock:
            keep={item.get("capture") for item in events if item.get("expires",0)>time.time()}
            for path in self.folder.glob("*.enc"):
                if re.fullmatch("[0-9a-f]{32}",path.stem) and path.stem not in keep:
                    path.unlink(missing_ok=True)

    def schedule(self, cleanup):
        with self.lock:
            if self.cleaner is None:
                def run():
                    while True:
                        time.sleep(600)
                        cleanup()
                self.cleaner = threading.Thread(target=run,daemon=True)
                self.cleaner.start()
