import json
import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import fall_ai
from monitor import settings, validate


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((90,160,3),np.uint8)
        self.review = fall_ai.Review()
        self.detector = SimpleNamespace(alerted=False, low_since=None, slide=None)
        self.presence = SimpleNamespace(people=[])
        self.future = Future()
        self.addCleanup(lambda: self.future.cancel())
        mock = patch.object(fall_ai._executor,"submit",return_value=self.future)
        self.submit = mock.start()
        self.addCleanup(mock.stop)

    def sample(self, now, y=.25):
        return self.review.observe(now,self.frame,6,self.presence,self.detector,((.5,y),(.5,y+.2)))

    def drop(self):
        for i,y in enumerate((.25,.30,.61,.72)):
            self.assertIsNone(self.sample(.6*i,y))
        self.assertEqual(len(self.submit.call_args.args[1]),4)

    def test_stale_job_skips_ollama(self):
        with patch("fall_ai.classify") as classify:
            self.assertIsNone(fall_ai.classify_recent([],fall_ai.time.monotonic()-11))
            classify.assert_not_called()

    def test_review_once(self):
        self.drop()
        self.assertIsNone(self.sample(2))
        self.future.set_result(True)
        self.assertTrue(self.sample(3).startswith(b"\xff\xd8"))
        self.assertIsNone(self.sample(4))
        self.assertEqual(self.review.status,fall_ai.LABEL)

    def test_primary_alert_prevents_duplicate(self):
        self.drop()
        self.detector.alerted=True
        self.future.set_result(True)
        self.assertIsNone(self.sample(2))
        self.detector.alerted=False
        self.assertIsNone(self.sample(3))

    def test_failure_or_late_result(self):
        self.drop()
        self.future.set_exception(ConnectionError())
        self.assertIsNone(self.sample(3))
        self.assertIn("indisponível",self.review.status)
        self.assertIsNone(self.sample(4))

    def test_expired(self):
        self.drop()
        self.future.set_result(True)
        self.assertIsNone(self.sample(44))
        self.assertIn("expirada",self.review.status)

    def test_no_descent(self):
        for t in range(9):
            self.sample(t)
        self.submit.assert_not_called()

    def test_schema(self):
        with patch("fall_ai.HTTPConnection") as http:
            response = http.return_value.getresponse.return_value
            response.status=200
            def classify(**kwargs):
                result = dict.fromkeys(fall_ai._FIELDS,True)
                result.update(kwargs)
                response.read.return_value=json.dumps({"response":json.dumps(result)}).encode()
                return fall_ai.classify([self.frame]*4)
            self.assertIsNone(classify())
            self.assertFalse(classify(incerto=False,terminou_no_chao=False))
            self.assertTrue(classify(incerto=False))
            with self.assertRaises(ValueError):
                classify(incerto="false")
            http.assert_called_with("127.0.0.1",11434,timeout=35)

    def test_local_model_status(self):
        with patch("fall_ai.HTTPConnection") as http:
            response=http.return_value.getresponse.return_value
            response.status=200
            response.read.return_value=b'{"models":[]}'
            self.assertIn("instale",fall_ai.check_model())
            response.read.return_value=b'{"models":[{"name":"gemma3:4b"}]}'
            self.assertIn("aguardando",fall_ai.check_model())
            response.status=503
            self.assertIn("indisponível",fall_ai.check_model())

    def test_camera_levels(self):
        for level,interval,width in (("low",30,256),("medium",15,320),("high",6,416)):
            camera=settings(dict(id=3,fall_level=level))
            validate(camera)
            self.assertEqual(camera["fall_level"],level)
            review=fall_ai.Review(level)
            review.observe(0,self.frame,6,self.presence,self.detector,None)
            self.assertEqual(review.samples[0][1].shape[1],width)
            review.samples.clear()
            review.last_request=0
            review.observe(interval-.1,self.frame,6,self.presence,self.detector,None)
            self.assertFalse(review.samples)
            review.observe(interval,self.frame,6,self.presence,self.detector,None)
            self.assertTrue(review.samples)
        with self.assertRaises(ValueError):
            validate(settings(dict(id=3,fall_level="invalid")))
        self.assertEqual(settings(dict(id=3))["fall_level"],"high")
        self.assertFalse(settings(dict(id=3,fall_ai=False))["fall_ai"])

    def test_option(self):
        camera=settings({"id":3})
        self.assertTrue(camera["fall_ai"])
        validate(dict(camera,fall_ai=False))
        with self.assertRaises(ValueError):
            validate(dict(camera,fall_ai="true"))
