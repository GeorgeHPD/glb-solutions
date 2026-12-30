import unittest

from detector import FallDetector
from monitor import AreaMonitor, scheduled, validate


class AreaTests(unittest.TestCase):
    person = (.3, .2, .5, .8)
    car = (.48, .5, .85, .82)

    def test_hours(self):
        self.assertTrue(scheduled("22:00", "06:00", "23:30"))
        self.assertTrue(scheduled("22:00", "06:00", "05:59"))
        self.assertFalse(scheduled("22:00", "06:00", "06:00"))
        self.assertTrue(scheduled("00:00", "00:00", "12:00"))

    def test_area_and_reentry(self):
        rule = AreaMonitor(dict(id=1, zone=[.2, .6, .7, .9], dwell=1))
        validate(rule.config)
        self.assertEqual(rule.update([(.1, .1, .2, .3)], [], 0, "12:00"), "Área livre")
        for second in (1, 1.5, 2):
            rule.update([self.person], [], second, "12:00")
        self.assertEqual(rule.event, "Pessoa na área")
        rule.update([self.person], [], 2.5, "12:00")
        self.assertIsNone(rule.event)
        rule.update([], [], 4, "12:00")
        self.assertFalse(rule.alerted)

    def test_vehicle_requires_both_and_schedule(self):
        rule = AreaMonitor(dict(id=2, mode="vehicle", begin="22:00", end="06:00", dwell=1))
        rule.update([self.person], [], 0, "22:00")
        self.assertIsNone(rule.low_since)
        for second in (1, 1.5, 2):
            rule.update([self.person], [self.car], second, "23:00")
        self.assertEqual(rule.event, "Pessoa próxima ao veículo")
        rule.update([self.person], [self.car], 3, "07:00")
        self.assertFalse(rule.alerted)

    def test_face_alone(self):
        detector = FallDetector()
        for tick in range(20):
            self.assertEqual(detector.update(None, tick / 10, 1, face=True), "Rosto visível")
        self.assertFalse(detector.alerted)
