from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import app
import telegram
import vehicle_ai


class Delivery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.alerts = telegram.Alerts(Path(temp.name))
        self.route = dict(id="family",ids=[1],enabled=True,photos=True,offline=True,
                          chat="-5",token="mock",all_events=False)
        self.alerts.config = [self.route]
        self.event = dict(camera="Teste",id=1,time="10h",message="Possível queda",
                          alarm=True,simulation=False)

    def test_enable_photos_preserves_filters(self):
        self.alerts.config=[dict(self.route,name="Test",photos=False),
                            dict(self.route,name="Other",id="other",enabled=False,photos=False)]
        def store(routes):
            self.alerts.config=routes
        with patch.object(self.alerts,"store",side_effect=store):
            response=self.alerts.setup(dict(action="enable_photos",routes=["family"]))
            self.assertEqual([r["photos"] for r in response["routes"]],[True,False])
            self.assertTrue(response["routes"][0]["falls_only"])
            self.assertEqual(response["routes"][0]["ids"],[1])
            with self.assertRaises(ValueError):
                self.alerts.setup(dict(action="enable_photos",routes=["other"]))

    def test_idle_encoding_keeps_alerts_and_live_streams(self):
        worker=app.CameraWorker(app.defaults()[1])
        self.assertTrue(worker.needs_jpeg(10,[]))
        worker.frame=b"preview"
        worker.last_jpeg=10
        self.assertFalse(worker.needs_jpeg(10.1,[("Andando",False)]))
        self.assertTrue(worker.needs_jpeg(10.1,[("Pessoa",True)]))
        self.assertTrue(worker.needs_jpeg(10.5,[]))
        worker.stream_until=13
        self.assertTrue(worker.needs_jpeg(10.1,[]))

    def test_signal_threshold(self):
        worker=app.CameraWorker(app.defaults()[1])
        with patch.object(app,"record_event") as record:
            for gap in (5,59,60,65,70,0,0):
                worker.check_signal(gap)
            self.assertEqual(record.call_count,2)
            self.assertTrue(all(c.args[-1] for c in record.call_args_list))

    def test_photos_and_connection(self):
        with patch("telegram.api") as api,patch("telegram.threading.Thread"):
            for _ in range(2):
                self.alerts.dispatch(self.event,b"image")
            self.alerts.run()
            self.assertEqual(api.call_count,2)
            self.assertEqual(api.call_args.args[1],"sendPhoto")
            self.assertEqual(api.call_args.kwargs["photo"],b"image")
            self.alerts.dispatch(dict(self.event,message="offline",alarm=False),None,True)
            self.alerts.run()
            self.assertEqual(api.call_args.args[1],"sendMessage")
            self.route["photos"]=False
            self.alerts.dispatch(self.event,b"image")
            self.alerts.run()
            self.assertNotIn("photo",api.call_args.kwargs)

    def test_fall_only_includes_ai(self):
        with patch("telegram.api") as api,patch("telegram.threading.Thread"):
            self.alerts.dispatch(dict(self.event,message="Possível queda · IA local"),b"evidence")
            self.alerts.dispatch(dict(self.event,message="Pessoa na área"),b"unrelated")
            self.alerts.run()
            api.assert_called_once()
            self.assertEqual(api.call_args.kwargs["photo"],b"evidence")

    def test_retry_and_revoke(self):
        with patch("telegram.api",side_effect=ValueError) as api,patch("telegram.threading.Thread"):
            self.alerts.dispatch(self.event,b"image")
            for attempt in range(4):
                job=self.alerts.pending.pop()
                self.assertEqual(job[-1],attempt)
                self.alerts.send(*job[2:])
            self.assertEqual(api.call_args.args[1],"sendMessage")
            self.assertFalse(self.alerts.pending)
            self.alerts.dispatch(self.event,b"test")
            self.alerts.config=[]
            self.alerts.run()
            self.assertEqual(api.call_count,4)
            self.assertEqual(api.call_args_list[2].args[1],"sendDocument")
            self.assertEqual(api.call_args_list[2].kwargs["photo"],b"image")

    def test_photo_upload(self):
        with patch("telegram.urllib.request.urlopen") as http:
            http.return_value.__enter__.return_value.read.return_value=b'{"ok":true,"result":true}'
            telegram.api("mock","sendPhoto",photo=b"frame-test",chat_id="-1",caption="Queda")
            request=http.call_args.args[0]
            self.assertIn("multipart/form-data",request.get_header("Content-type"))
            self.assertIn(b"frame-test",request.data)

    def test_visual_model(self):
        with patch("vehicle_ai.HTTPConnection") as http:
            response=http.return_value.getresponse.return_value
            response.status=200
            response.read.return_value=json.dumps({"response":json.dumps(dict(
                tipo="Furgão",marca="",modelo="",cor="Branco"))}).encode()
            self.assertEqual(vehicle_ai.describe(b"test"),"Furgão · Branco")
            http.assert_called_once_with("127.0.0.1",11434,timeout=40)
