"""Leitura contínua, independente do tempo gasto pela análise."""
import queue
import threading
import time

import cv2
import numpy as np


def green_artifact(image):
    # YUV incompleto pode virar faixas verdes quase uniformes, com R e B zerados.
    sample = cv2.resize(image, (96, 72), interpolation=cv2.INTER_NEAREST)
    blue, green, red = cv2.split(sample)
    clipped = (blue <= 8) & (red <= 8) & (green >= 75)
    rows = clipped.mean(axis=1) >= 0.70
    return bool(np.any(np.convolve(rows.astype(int), np.ones(12), mode="valid") == 12))


class LatestFrame:
    def __init__(self, capture, stop):
        self.capture = capture
        self.stop = stop
        self.closed = threading.Event()
        self.frames = queue.Queue(maxsize=1)
        self.thread = threading.Thread(target=self._pump, daemon=True)
        self.thread.start()

    def _pump(self):
        try:
            while not self.closed.is_set() and not self.stop.is_set():
                ok, image = self.capture.read()
                if not ok or image is None:
                    break
                try:
                    self.frames.get_nowait()
                except queue.Empty:
                    pass
                self.frames.put_nowait((time.monotonic(), image))
        except cv2.error:
            pass
        finally:
            self.closed.set()
            self.capture.release()

    def read(self):
        deadline = time.monotonic() + 5
        while not self.stop.is_set() and time.monotonic() < deadline:
            try:
                stamp, image = self.frames.get(timeout=0.2)
                if time.monotonic() - stamp < 2:
                    return True, image
            except queue.Empty:
                if self.closed.is_set():
                    break
        return False, None

    def release(self):
        # Somente a thread de leitura pode liberar o decodificador em uso.
        self.closed.set()
        self.thread.join(timeout=5.5)
