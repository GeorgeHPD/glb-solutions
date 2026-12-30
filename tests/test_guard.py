import unittest
import numpy as np
from monitor import AreaMonitor, near_vehicle


class GuardTests(unittest.TestCase):
    car = ("Carro", (.1,.4,.5,.9))
    close = (.04,.2,.15,.8)
    sidewalk = (.78,.2,.9,.8)

    def setUp(self):
        self.rule = AreaMonitor(dict(id=1, mode="area", dwell=1,
            zone=[.7,0,1,1], vehicle_zone=[[.05,.3],[.6,.3],[.55,.95],[.1,.95]]))
        self.guard = self.rule.traffic
        self.image = np.zeros((200,300,3),np.uint8)

    def tick(self, now, objects, people):
        self.rule.update(people,[box for _,box in objects],now,"12:00")
        self.guard.process(objects,people,now,self.image,self.image,near_vehicle,self.rule.config)

    def test_independent_alerts_and_departure(self):
        for i in range(5):
            self.tick(i/2,[self.car],[])
        self.assertIsNotNone(self.guard.parked)
        for i in range(5,8):
            self.tick(i/2,[self.car],[self.close,self.sidewalk])
        self.assertEqual(self.guard.guard_event,"Pessoa próxima ao veículo")
        self.assertEqual(self.rule.event,"Pessoa na área")
        self.tick(4,[],[self.sidewalk])
        self.assertIsNone(self.guard.guard_event)
        self.tick(5,[],[self.sidewalk])
        self.assertIsNone(self.guard.parked)
        self.assertFalse(self.guard.confirmed)
        self.assertTrue(self.rule.alerted)

    def test_empty_or_wrong_space(self):
        for i in range(12):
            self.tick(i/2,[("Moto",(.68,.4,.93,.8))],[self.close])
            self.assertIsNone(self.guard.parked)
            self.assertIsNone(self.guard.warning)
            self.assertFalse(self.rule.alerted)

    def test_walk_by_and_different_people_do_not_combine(self):
        for i in range(6):
            self.tick(i/2,[self.car],[])
        for i in range(13):
            x=.01+i*.04
            self.tick(3+i*.2,[self.car],[(x,.1,x+.13,.8)])
            self.assertFalse(self.guard.confirmed)
            self.assertIsNone(self.guard.warning)
        for i in range(10):
            p=self.close if i<5 else (.39,.1,.46,.8)
            self.tick(7+i*.15,[self.car],[p])
            self.assertFalse(self.guard.confirmed)

    def test_motion_inside_parked_vehicle(self):
        for i in range(6):
            self.tick(i/2,[self.car],[self.close])
        self.image[90:140,50:95] = 200
        self.tick(3,[self.car],[self.close])
        self.assertEqual(self.guard.guard_event,"Possível interação com veículo")
        self.assertFalse(self.rule.alerted)
        self.tick(3.5,[self.car],[self.close])
        self.assertIsNone(self.guard.guard_event)
        self.rule.update([],[],4,"12:00")
        self.rule.config.update(begin="21:00",end="23:00")
        self.rule.update([],[],5,"12:00")
        self.assertIsNone(self.guard.parked)

    def test_short_passage(self):
        for i in range(4):
            self.tick(i*.4,[self.car],[self.close])
            self.assertIsNone(self.guard.parked)
        self.tick(3,[],[self.close])
        self.assertIsNone(self.guard.warning)
