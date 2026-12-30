from collections import deque
from dataclasses import dataclass, field
import math
from zones import contains
import sqlite3
import vehicle_ai

import cv2
import numpy as np


def center(box):
    x, y, r, b = box
    return (x+r)/2, (y+b)/2


def distance(a, b):
    return math.dist(center(a), center(b)) / max(.04, a[2]-a[0], a[3]-a[1])


def region(image, box):
    h, w = image.shape[:2]
    x, y, r, b = box
    return image[max(0,int(y*h)):max(0,int(b*h)), max(0,int(x*w)):max(0,int(r*w))]


def ambiguous(person, score, bikes):
    x, y, r, b = person
    for a, t, c, d in bikes:
        overlap = max(0,min(c,r)-max(a,x))*max(0,min(b,d)-max(t,y))
        if overlap > .6*(r-x)*(b-y) and y >= t-.12*(d-t) and score < .78:
            return True
    return False


@dataclass
class Track:
    kind: str
    box: tuple
    seen: float
    history: deque = field(default_factory=deque)
    moving_until: float = -1
    nearby: float = None
    activity: float = -10
    visit: int = None
    label: str = ""
    last_active: float = -10

    def observe(self, box, now, changed):
        self.seen = now
        self.box = box
        self.history.append((now, box))
        while now - self.history[0][0] > 1.25:
            self.history.popleft()
        if len(self.history) >= 3 and changed:
            start, origin = self.history[0]
            if now-start >= .12 and distance(origin, box) > .18 and distance(origin, self.history[-2][1]) > .09:
                self.moving_until = now + .55
        return now < self.moving_until


class Traffic:
    def __init__(self, camera, registry):
        self.camera = camera
        self.registry = registry
        self.tracks = []
        self.previous = None
        self.event = None
        self.clear_guard()

    def clear_guard(self):
        self.event = None
        self.parked = None
        self.estimate = {}
        self.first = self.seen = None
        self.near_since = self.last_near = None
        self.nearby_people = []
        self.stays = []
        self.warning = self.guard_event = None
        self.confirmed = False
        self.interacted = False

    @staticmethod
    def in_space(config, box):
        return contains(config["vehicle_zone"], (box[0], box[1], box[2], center(box)[1]))

    def guard(self, objects, people, now, config, near, delta):
        self.guard_event = None
        if self.seen is not None and now-self.seen > 1.25:
            self.clear_guard()
        candidates = [(kind, box) for kind,box in objects if self.in_space(config,box)]
        if candidates:
            kind, box = max(candidates, key=lambda pair: (pair[1][2]-pair[1][0])*(pair[1][3]-pair[1][1]))
            if self.first is None or distance(self.anchor,box) > .18 or kind != self.kind:
                self.clear_guard()
                self.first, self.anchor, self.kind = now, box, kind
                self.observations = 0
            self.observations += 1
            self.seen = now
            if now-self.first >= 2 and self.observations >= 3:
                self.parked = box
        if not self.parked:
            return
        # Track feet independently. A wider silhouette (e.g. a bag) or two
        # successive pedestrians must not accumulate one shared dwell timer.
        available = [s for s in self.stays if now-s[2] <= .65]
        current = []
        for person in people:
            if not near(person,self.parked):
                continue
            x,y,r,b = person
            foot = ((x+r)/2,b)
            radius = max(.025,min(.10,(b-y)*.20))
            match = min(available,key=lambda s:math.dist(s[0],foot),default=None)
            if match and math.dist(match[0],foot) <= radius:
                available.remove(match)
                current.append((match[0],match[1],now,person))
            else:
                current.append((foot,now,now,person))
        self.stays = current+available
        settled = [s for s in current if now-s[1] >= config["dwell"]]
        self.nearby_people = [s[3] for s in settled]
        if not any(now-s[1]>=config["dwell"] for s in self.stays):
            self.near_since = self.warning = None
            self.confirmed = self.interacted = False
        if not self.nearby_people:
            return
        if self.near_since is None:
            self.near_since = min(s[1] for s in settled)
            self.warning = "Pessoa próxima ao veículo"
        self.last_near = now
        if now-self.near_since < config["dwell"] or now-self.seen > .6:
            return
        patch = region(delta,self.parked)
        if not self.interacted and patch.size and np.mean(patch > 24) > .035:
            self.warning = "Possível interação com veículo"
            self.interacted = True
            self.guard_event = self.warning
        elif not self.confirmed:
            self.guard_event = self.warning
        self.confirmed = True

    def detail(self):
        return self.estimate.get("text",self.kind)

    def process(self, objects, people, now, image, original, near, config):
        self.event = None
        gray = cv2.resize(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (320, 240))
        delta = cv2.absdiff(gray, self.previous if self.previous is not None else gray)
        self.previous = gray
        if config.get("vehicle_zone"):
            self.guard(objects, people, now, config, near, delta)
            ai = config.get("vehicle_ai") and self.camera.get("type")!="simulation"
            if self.parked and ai and not self.estimate:
                self.estimate["text"] = self.kind + " · analisando"
                vehicle_ai.submit(region(original,self.parked),
                                  lambda text, result=self.estimate: result.update(text=text))
            if self.guard_event:
                kind, box = self.kind, self.parked
                label = "Possível interação" if self.interacted else "Pessoa próxima"
                if self.registry and self.camera["type"] != "simulation":
                    try:
                        visit = self.registry.add(self.camera, kind, label)
                        if ai:
                            self.registry.estimate(visit,self.detail())
                    except sqlite3.Error:
                        self.registry.state = "Erro ao gravar registros"
            return []
        self.tracks = [t for t in self.tracks if now-t.seen < 1.2]
        available = self.tracks.copy()
        active = []
        for kind, box in objects:
            track = min((t for t in available if t.kind == kind and distance(t.box, box) < .7),
                        key=lambda t: distance(t.box, box), default=None)
            if track is None:
                track = Track(kind, box, now)
                self.tracks.append(track)
            else:
                available.remove(track)
            patch = region(delta, box)
            changed = patch.size and np.mean(patch > 24) > .035
            moving = track.observe(box, now, changed)
            in_zone = contains(config["zone"], box)
            close = not config.get("vehicle_zone") and any(
                near(p, box) and contains(config["zone"], p) for p in people)
            if close and not moving:
                if track.nearby is None:
                    track.nearby = now
                if changed:
                    track.activity = now
            else:
                track.nearby = None
                track.activity = -10
            interaction = (track.nearby is not None and now-track.nearby >= config["dwell"]
                           and now-track.activity < 1)
            if not ((in_zone and moving) or interaction):
                continue
            label = "Possível interação" if interaction else "Em movimento"
            active.append((kind, box, label))
            if track.label != label or now-track.last_active > 3:
                track.label = label
                track.visit = None
                self.event = f"{kind} · {label.lower()}"
                if self.registry:
                    try:
                        track.visit = self.registry.add(self.camera, kind, label)
                        if config.get("vehicle_ai") and self.camera.get("type")!="simulation":
                            vehicle_ai.submit(region(original,box),
                                lambda text, visit=track.visit: self.registry.estimate(visit,text))
                    except sqlite3.Error:
                        self.registry.state = "Erro ao gravar registros"
            track.last_active = now
        return active
