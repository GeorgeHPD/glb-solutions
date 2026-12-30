import threading
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from rtsp_reader import LatestFrame, green_artifact


class StreamTests(unittest.TestCase):
    def test_reconnect_after_persistent_green_frames(self):
        import app
        camera = app.defaults()[0]
        camera.update(app.monitor.settings(camera))
        camera.update(type="intelbras", channel=5)
        worker = app.CameraWorker(camera)
        bad = np.full((120, 160, 3), (0, 120, 0), np.uint8)
        good = np.full_like(bad, 110)
        reader = MagicMock()
        reader.read.side_effect = [(True, bad), (True, bad), (True, good)]
        messages = []

        def record(camera, message, *args):
            messages.append(message)
            if message == "Vídeo restabelecido":
                worker.stop_event.set()

        with patch.object(app.cv2, "VideoCapture"), patch.object(app, "LatestFrame", return_value=reader) as open_reader, \
             patch.object(app, "create_auxiliary") as auxiliary, patch.object(app, "record_event", record), \
             patch.object(app.monitor.AreaMonitor, "analyze", return_value="Área livre") as analyze, \
             patch.object(app, "time") as clock:
            clock.monotonic.side_effect = range(100)
            auxiliary.return_value.__enter__.return_value.detect.return_value.detections = []
            worker.start()
            worker.thread.join(4)
            worker.stop_event.set()
            self.assertEqual(open_reader.call_count, 2)
            self.assertEqual(analyze.call_count, 1)
            self.assertEqual(messages, ["Falha na imagem. Reconectando", "Vídeo restabelecido"])
            self.assertIsNotNone(worker.frame)

    def test_green_bands(self):
        frame = np.full((360, 480, 3), 110, np.uint8)
        frame[90:, 60:] = (0, 120, 0)
        self.assertTrue(green_artifact(frame))

    def test_normal_greenery_and_small_overlay(self):
        frame = np.full((360, 480, 3), (35, 140, 22), np.uint8)
        frame[:15] = (0, 255, 0)
        self.assertFalse(green_artifact(frame))

    def test_slow_analysis_skips_backlog_and_reports_disconnect(self):
        class Camera:
            released = False
            index = 0

            def read(self):
                self.index += 1
                return self.index <= 100, self.index

            def release(self):
                self.released = True

        camera = Camera()
        reader = LatestFrame(camera, threading.Event())
        self.assertTrue(reader.closed.wait(2))
        self.assertEqual(reader.read(), (True, 100))
        self.assertEqual(reader.read(), (False, None))
        reader.release()
        self.assertTrue(camera.released)
