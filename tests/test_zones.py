import unittest
from zones import validate_zone, contains
from monitor import AreaMonitor


class PolygonTests(unittest.TestCase):
    sidewalk = [[.83,.3],[.96,.3],[.84,1],[.5,1],[.72,.68]]

    def test_diagonal(self):
        validate_zone(self.sidewalk)
        rule = AreaMonitor(dict(id=1, zone=self.sidewalk, dwell=1))
        self.assertEqual(rule.update([(.5,.1,.6,.45)], [], 0, "12:00"), "Área livre")
        for t in (1,1.5,2):
            rule.update([(.73,.3,.83,.8)], [], t, "12:00")
        self.assertTrue(rule.alerted)

    def test_concave_and_legacy(self):
        zone = [[0,0],[1,0],[1,.4],[.4,.4],[.4,1],[0,1]]
        validate_zone(zone)
        self.assertFalse(contains(zone, (.7,.1,.9,.8)))
        self.assertTrue(contains(zone, (.3,.1,.5,.8)))
        self.assertTrue(contains([0,0,1,1], (.7,.1,.9,.8)))

    def test_invalid(self):
        for zone in ([], None, [[0,0],[1,0],[0,0]], [[0,0],[1,1],[1,0],[0,.6]],
                     [[0,0],[0,1],[1,2]], [0,1,1,0]):
            with self.assertRaises(ValueError):
                validate_zone(zone)
