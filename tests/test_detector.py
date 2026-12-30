import unittest

from detector import FallDetector, PresenceGuard
from types import SimpleNamespace as NS


class Garage(unittest.TestCase):
    def setUp(self):
        self.guard=PresenceGuard()
        self.shape=(480,640,3)
        self.points=[(.5,.5,.9)]*33
        self.torso=((.5,.25),(.5,.51))

    def test_idle_frames_are_not_events(self):
        detector=FallDetector()
        for now in (1,1.8,3):
            self.assertEqual(detector.update(None,now,1),"Nenhuma pessoa detectada")
            self.assertIsNone(detector.event)
        self.assertEqual(self.guard.summary(),"Nenhuma pessoa detectada")
        self.guard.people=[((0,0,1,1),.65)]
        self.assertEqual(self.guard.summary(),"Postura incerta")

    def item(self,kind,score,x=200):
        return NS(categories=[NS(category_name=kind,score=score)],
                  bounding_box=NS(origin_x=x,origin_y=50,width=220,height=350))

    def frame(self,t,items,light=32):
        model=NS(detect=lambda _:NS(detections=items))
        self.guard.scan(model,None,self.shape,t,light,25)
        return self.guard.accept(self.torso,self.points,t,self.shape)

    def test_dark_cars(self):
        objects=[self.item("car",.89),self.item("car",.83,420),self.item("person",.58)]
        for tick in range(32):
            self.assertFalse(self.frame(tick/10,objects))
        self.assertIn("2 veículos",self.guard.summary())

    def test_person_must_match_torso(self):
        for tick in range(10):
            self.assertFalse(self.frame(tick/3,[self.item("person",.96,0)]))

    def test_confirmed_person_and_brief_loss(self):
        person=[self.item("person",.9)]
        for t in (0,.1,.2,.3,.4):
            self.assertFalse(self.frame(t,person))
        self.assertTrue(self.frame(.6,person))
        self.torso=((.28,.72),(.55,.73))
        self.assertTrue(self.frame(1.8,[]))
        self.assertFalse(self.frame(2.9,[]))


class BoxFalls(unittest.TestCase):
    def test_pose_lost_and_recovery(self):
        guard, detector = PresenceGuard(), FallDetector()
        standing = (.4,.18,.6,.85)
        down = (.25,.62,.80,.89)
        events = []
        for i,box in enumerate([standing]*4+[None]*3+[down]*6+[standing]*9):
            now = i*.3
            guard.scanned = now
            guard.people = [(box,.86)] if box else []
            guard.track_boxes(now,4/3)
            detector.update(None,now,4/3)
            detector.check_boxes(guard,now,None)
            if detector.event:
                events.append(detector.event)
        self.assertEqual(events.count("Possível queda"),1)
        self.assertFalse(detector.alerted)

    def test_edge_needs_confirmed_reclining_person_and_descent(self):
        for confirmed in (False,True):
            p,d=PresenceGuard(),FallDetector()
            if confirmed:
                d.reclining_height,d.reclining_time=.66,1
            for i,box in enumerate([(.1,.42,.59,.98)]*5+[(.3,.73,.68,1)]*2):
                p.people=[(box,.56)]
                p.scanned=i*.3
                p.track_boxes(p.scanned,1.7)
                d.check_boxes(p,p.scanned,None)
                if i<6:
                    self.assertFalse(d.alerted)
            self.assertEqual(d.alerted,confirmed)

    def test_no_alarm_from_sofa_or_unrelated_people(self):
        guard = PresenceGuard()
        for i,box in enumerate([(.1,.1,.25,.84)]*4+[(.6,.61,.99,.84)]*6):
            guard.people = [(box,.95)]
            guard.track_boxes(i*.3,4/3)
            self.assertFalse(guard.descent)


class Transitions(unittest.TestCase):
    upright = ((.5, .2), (.5, .45))
    lying = ((.26, .75), (.55, .76))

    def setUp(self):
        self.detector = FallDetector()
        self.events = []

    def frames(self, start, stop, pose):
        for tick in range(start, stop):
            self.detector.update(pose, tick / 10, 4 / 3)
            if self.detector.event:
                self.events.append(self.detector.event)

    def test_descent_occlusion_and_recovery(self):
        self.frames(0, 10, self.upright)
        self.frames(10, 13, ((.5, .48), (.5, .73)))
        self.frames(13, 15, None)
        self.frames(15, 18, self.lying)
        self.frames(18, 20, None)
        self.frames(20, 42, self.lying)
        self.assertTrue(self.detector.alerted)
        self.frames(42, 60, self.upright)
        self.assertFalse(self.detector.alerted)
        self.assertEqual(self.events, ["Em pé", "Possível queda", "Retorno à postura vertical"])

    def test_occlusion_then_low_with_interrupted_angle(self):
        self.frames(0,10,self.upright)
        self.frames(10,19,None)
        self.frames(19,23,self.lying)
        self.frames(23,24,((.5,.68),(.5,.82)))
        self.frames(24,31,self.lying)
        self.assertEqual(self.events.count("Possível queda"),1)

    def test_diagonal_after_large_descent(self):
        self.frames(0,10,self.upright)
        self.frames(10,24,((.38,.57),(.54,.78)))
        self.assertTrue(self.detector.alerted)

    def test_one_low_sample_then_loss_is_not_confirmation(self):
        self.frames(0,10,self.upright)
        self.frames(10,11,self.lying)
        self.frames(11,20,None)
        self.frames(20,21,self.lying)
        self.assertFalse(self.detector.alerted)

    def test_sitting_before_lying_on_sofa(self):
        from unittest.mock import patch
        self.frames(0,10,self.upright)
        with patch.object(self.detector,"leg_posture",return_value="Sentado"):
            self.frames(10,18,((.5,.32),(.5,.55)))
        self.frames(18,40,self.lying)
        self.assertNotIn("Possível queda",self.events)

    def test_lying_without_descent(self):
        self.frames(0, 25, self.lying)
        self.assertEqual(self.events, ["Deitado"])

    def test_bending_and_long_tracking_loss(self):
        self.frames(0, 10, self.upright)
        self.frames(10, 22, ((.22, .47), (.5, .45)))
        self.frames(22, 35, None)
        self.frames(35, 58, self.lying)
        self.assertNotIn("Possível queda", self.events)

    def test_two_support_falls_with_seated_recovery(self):
        from unittest.mock import patch
        sofa=((.45,.63),(.32,.69))
        floor=((.68,.82),(.54,.94))
        seated=((.35,.51),(.34,.73))
        slide=((.42,.71),(.4,.94))
        self.frames(0,18,sofa)
        self.frames(18,21,None)
        self.frames(21,34,floor)
        self.assertTrue(self.detector.alerted)
        with patch.object(self.detector,"leg_posture",return_value="Sentado"):
            self.frames(34,60,seated)
        self.assertFalse(self.detector.alerted)
        self.frames(60,82,slide)
        self.assertTrue(self.detector.alerted)
        self.assertEqual(self.events.count("Possível queda"),2)

    def test_sofa_turn_and_brief_slide(self):
        sofa=((.45,.63),(.32,.69))
        self.frames(0,14,sofa)
        self.frames(14,25,((.33,.68),(.48,.71)))
        self.frames(25,29,((.45,.81),(.32,.93)))
        self.frames(29,41,sofa)
        self.assertNotIn("Possível queda",self.events)

    def test_brief_horizontal_pose(self):
        self.frames(0, 10, self.upright)
        self.frames(10, 15, self.lying)
        self.frames(15, 30, self.upright)
        self.assertEqual(self.events, ["Em pé"])
