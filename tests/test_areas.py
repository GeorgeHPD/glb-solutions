import unittest
from datetime import datetime
import numpy as np

from areas import Pool, paused, validate_areas, validate_pause
from monitor import AreaMonitor


def region(name,kind,left,right):
    return dict(name=name,kind=kind,zone=[left,0,right,1])


class AreaRules(unittest.TestCase):
    friday = datetime(2026,1,2,9)
    pause = dict(name="Feira",day=4,start="04:00",end="17:00")
    frame = np.zeros((120,160,3),np.uint8)
    left = (.1,.1,.3,.7)
    right = (.6,.1,.8,.7)

    def test_schedule(self):
        validate_pause(self.pause)
        for hour,expected in [(3,False),(4,True),(16,True),(17,False)]:
            self.assertEqual(paused(self.pause,self.friday.replace(hour=hour)),expected)
        overnight=dict(self.pause,start="22:00",end="03:00")
        self.assertTrue(paused(overnight,datetime(2026,1,3,1)))
        self.assertFalse(paused(overnight,datetime(2026,1,2,1)))
        with self.assertRaises(ValueError):
            validate_pause(dict(self.pause,day=7))

    def test_independent(self):
        rule=AreaMonitor(dict(id=1,dwell=1,areas=[region("A","person",0,.4),region("B","person",.5,1)]))
        rule.evaluate([self.left],[],0,self.friday,self.frame)
        rule.evaluate([self.left,self.right],[],1,self.friday,self.frame)
        self.assertTrue(rule.area_states["A"]["alert"])
        self.assertFalse(rule.area_states["B"]["alert"])
        rule.evaluate([self.left,self.right],[],2,self.friday,self.frame)
        self.assertEqual(rule.messages,[("B · Pessoa na área",True)])

    def test_two_parking_spaces(self):
        rule=AreaMonitor(dict(id=1,dwell=1,areas=[region("A","vehicle",0,.4),region("B","vehicle",.5,1)]))
        for i in range(9):
            rule.evaluate([self.left],[("Carro",self.left)],i/2,self.friday,self.frame)
        self.assertTrue(rule.area_states["A"]["alert"])
        self.assertEqual(rule.area_states["B"]["status"],"Aguardando veículo")

    def test_pool_during_street_pause(self):
        rule=AreaMonitor(dict(id=1,pause=self.pause,areas=[region("Rua","person",0,1),region("Água","pool",.5,1)]))
        rule.evaluate([self.right],[],0,self.friday,self.frame)
        self.assertTrue(rule.alerted)
        self.assertEqual(rule.area_states["Rua"]["status"],"Pausada")
        self.assertEqual(len(rule.messages),1)
        rule.evaluate([],[],2,self.friday,self.frame)
        self.assertIn("não localizada",rule.alert_text)
        rule.evaluate([],[],3,self.friday,self.frame)
        self.assertEqual(rule.messages,[])

    def test_pool_drop_and_exit(self):
        rule=Pool([.2,.5,.9,.95])
        rule.update([(.3,0,.5,.35)],0)
        _,event=rule.update([(.31,.27,.51,.62)],.4)
        self.assertIn("Possível queda",event)
        rule.update([(.31,.12,.51,.49)],.6)
        self.assertIsNone(rule.message)

    def test_duplicates(self):
        with self.assertRaises(ValueError):
            validate_areas([region("A","pool",0,1),region("a","person",0,.5)])
