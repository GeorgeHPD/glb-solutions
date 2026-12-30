import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import camera_store
from wa_alerts import WhatsApp


class WhatsAppTests(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        folder=Path(root.name)
        key=patch.object(camera_store,"key_path",return_value=folder/"test.key")
        key.start()
        self.addCleanup(key.stop)
        self.wa=WhatsApp(folder)
        self.room="sample@g.us"
        self.wa.bridge.update(dict(state="ready",account="abc",groups=[dict(id=self.room,name="Grupo privado")]))
        self.body=dict(action="save",chat=self.room,enabled=True,ids=[1],events=["fall"],photos=True)
        self.event=dict(id=1,simulation=False,alarm=True,kind="fall",time="12h",message="Possível queda",camera="Sala")

    def test_filters(self):
        self.wa.setup(self.body,{1,2})
        self.assertNotIn(b"Grupo privado",self.wa.path.read_bytes())
        self.wa.config=None
        with patch.object(self.wa.bridge,"request") as request,patch("telegram.threading.Thread"):
            for change in [dict(id=2),dict(simulation=True),dict(kind="person"),dict(alarm=False)]:
                self.wa.dispatch(dict(self.event,**change),b"ignore")
            self.wa.dispatch(self.event,b"ignore",True)
            self.assertFalse(self.wa.pending)
            self.wa.dispatch(self.event,b"jpeg")
            self.wa.run()
            request.assert_called_once()
            self.assertEqual(request.call_args.kwargs["photo"],"anBlZw==")
            self.assertEqual(request.call_args.kwargs["group"],self.room)
            self.assertEqual(request.call_args.kwargs["account"],"abc")

    def test_group_validation(self):
        for change in [dict(chat="other@g.us"),dict(ids=[2]),dict(events=[]),dict(events=["x"])]:
            with self.assertRaises(ValueError):
                self.wa.setup(dict(self.body,**change),{1})
        self.wa.setup(self.body,{1})
        self.wa.bridge.account="different"
        self.assertFalse(self.wa.snapshot()["routes"][0]["matches"])
        self.wa.setup(dict(action="disconnect"),{1})
        self.assertFalse(self.wa.load()[0]["enabled"])
        self.assertFalse(self.wa.bridge.marker.exists())

    def test_qr_only_during_pairing(self):
        self.wa.bridge.update(dict(state="qr",qr="ZmFrZQ=="))
        self.assertEqual(self.wa.bridge.qr,b"fake")
        self.wa.bridge.update(dict(state="syncing"))
        self.assertFalse(self.wa.bridge.qr)
