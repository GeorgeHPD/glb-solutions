import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

import cv2
import numpy as np

from monitor import AreaMonitor
from plates import Registry, models, recognize
from vehicles import ambiguous


class VehicleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.registry = Registry(Path(self.temp.name))
        self.registry.submit = lambda *args: None
        self.camera = dict(id=1, type="intelbras", channel=5, name="Teste", dwell=1)
        self.rule = AreaMonitor(self.camera, self.registry)

    def run_frame(self, now, vehicles, people=(), changed=False):
        image = np.zeros((240, 320, 3), np.uint8)
        if changed:
            image[:] = 120
        for _, (x,y,r,b) in vehicles:
            cv2.rectangle(image, (int(x*320),int(y*240)), (int(r*320),int(b*240)), (255,80,20),-1)
        if changed:
            image[140:160,100:170] = 255
        from monitor import near_vehicle
        return self.rule.traffic.process(vehicles, people, now, image, image, near_vehicle, self.rule.config)

    def test_vehicle_names_follow_confirmed_plate(self):
        import sqlite3
        from contextlib import closing
        reg = self.registry
        with self.assertRaises(ValueError):
            reg.name_vehicle("ABC1D23", "Azul")
        reg.add(self.camera, "Carro", "Passagem")
        with closing(sqlite3.connect(reg.db, isolation_level=None)) as db:
            db.execute("UPDATE visits SET plate='ABC1D23'")
            reg.name_vehicle("ABC1D23", "Azul")
            reg.add(self.camera, "Carro", "Passagem")
            self.assertEqual([r["description"] for r in reg.page(100,1,5)], [None,"Azul"])
            reg.name_vehicle("ABC1D23", "")
            self.assertIsNone(reg.page(100,1,5)[1]["description"])
            reg.name_vehicle("ABC1D23", "Azul")
            db.execute("UPDATE visits SET stamp=0")
            reg.cleanup()
            self.assertFalse(db.execute("SELECT * FROM vehicle_names").fetchall())

    def test_parked_then_moving(self):
        for i in range(10):
            self.assertFalse(self.run_frame(i/10, [("Moto",(.2,.3,.4,.8))]))
        for i in range(1,8):
            x = .2+i*.035
            moving = self.run_frame(1+i/10, [("Moto",(x,.3,x+.2,.8))])
        self.assertTrue(moving)
        rows = self.registry.page(100,1,5)
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]["kind"],rows[0]["channel"]),("Moto",5))

    def test_parked_interaction(self):
        vehicle = [("Carro",(.3,.4,.6,.8))]
        people = [(.22,.1,.41,.8)]
        for tick in range(12):
            self.assertFalse(self.run_frame(tick/10, vehicle, people))
        active = self.run_frame(1.2,vehicle,people,True)
        self.assertEqual(active[0][2], "Possível interação")

    def test_bike_overlap(self):
        bike = (.2,.4,.6,.8)
        self.assertTrue(ambiguous(bike,.5,[bike]))
        self.assertFalse(ambiguous((.2,.1,.4,.8),.6,[bike]))

    def test_only_inside_person_is_red(self):
        self.rule.config["zone"] = [0,0,.5,1]
        detections = [NS(categories=[NS(category_name="person",score=.9)],
                         bounding_box=NS(origin_x=x,origin_y=25,width=50,height=120)) for x in (30,180)]
        model = NS(detect=lambda _: NS(detections=detections))
        for now in (0,.5,1):
            image = np.zeros((240,320,3),np.uint8)
            self.rule.analyze(model,image,now,True)
            self.assertEqual(tuple(image[80,30]),(30,30,255))
            self.assertEqual(tuple(image[80,180]),(100,240,180))
            self.assertEqual(self.rule.alerted,now>=1)

    @unittest.skipUnless(Path("data/cct_s_v2_global.onnx").exists(), "Modelos locais opcionais")
    def test_synthetic_plate(self):
        image = np.full((260,600,3),75,np.uint8)
        cv2.rectangle(image,(146,74),(454,185),(245,245,245),-1)
        cv2.rectangle(image,(146,74),(454,94),(140,40,0),-1)
        cv2.putText(image,"BRASIL",(270,90),0,.45,(255,255,255),1,16)
        cv2.putText(image,"ABC1D23",(154,165),0,2.05,(0,0,0),5,16)
        self.assertEqual(recognize(models(Path("data")),image),"ABC1D23")
