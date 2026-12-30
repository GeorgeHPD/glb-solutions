"""Named polygons, weekly street pauses and experimental pool observations."""
from collections import deque
import math
import re

from zones import contains, validate_zone


def legacy(person, vehicle):
    areas = [{"name":"Pessoa 1", "kind":"person", "zone":person}]
    if vehicle:
        areas.append({"name":"Veículo 1", "kind":"vehicle", "zone":vehicle})
    return areas


def validate_areas(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 32:
        raise ValueError
    names = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {"name","kind","zone"}:
            raise ValueError
        name = item["name"]
        if not isinstance(name,str) or not 1 <= len(name.strip()) <= 40 or name.strip().casefold() in names:
            raise ValueError
        names.add(name.strip().casefold())
        if item["kind"] not in ("person","vehicle","pool"):
            raise ValueError
        validate_zone(item["zone"])


def validate_pause(pause):
    if pause is None:
        return
    if not isinstance(pause,dict) or set(pause) != {"day","start","end","name"}:
        raise ValueError
    if type(pause["day"]) is not int or not 0 <= pause["day"] <= 6:
        raise ValueError
    if not isinstance(pause["name"],str) or not 1 <= len(pause["name"].strip()) <= 40:
        raise ValueError
    for key in ("start","end"):
        if not isinstance(pause[key],str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d",pause[key]):
            raise ValueError
    if pause["start"] == pause["end"]:
        raise ValueError


def paused(pause, date):
    if not pause:
        return False
    day, start, end = pause["day"], pause["start"], pause["end"]
    clock = date.strftime("%H:%M")
    if start < end:
        return date.weekday() == day and start <= clock < end
    return ((date.weekday() == day and clock >= start) or
            (date.weekday() == (day+1)%7 and clock < end))


class Pool:
    """Visual cues only. Never infer medical distress or safety from a missing track."""
    def __init__(self, zone):
        self.zone = zone
        self.reset()

    def reset(self):
        self.history = deque(maxlen=30)
        self.last = None
        self.message = None
        self.missing = False
        self.rapid = False

    def update(self, people, now):
        inside = [p for p in people if contains(self.zone,p) or
                  contains(self.zone,(p[0],p[1],p[2],(p[1]+p[3])/2))]
        event = None
        while self.history and now-self.history[0][0] > .9:
            self.history.popleft()
        if inside:
            if self.last is None or self.missing:
                event = self.message = "Pessoa na área da piscina"
                self.rapid = self.missing = False
            # A single continuous track reduces jumps between different swimmers.
            if len(people) == 1 and not self.rapid:
                x,y,r,b = inside[0]
                for stamp,old in self.history:
                    ox,oy,oright,ob = old
                    if (.12 <= now-stamp <= .9 and abs(x+r-ox-oright) < .32
                            and (y+b-oy-ob)/2 > max(.09,.38*(ob-oy))
                            and math.dist(((x+r)/2,b),((ox+oright)/2,ob)) < .45):
                        self.rapid = True
                        event = self.message = "Possível queda na piscina · verifique agora"
                        break
            self.last = now
        elif self.last is not None:
            if len(people)==1 and self.history and now-self.history[-1][0] <= .5:
                p, q = people[0], self.history[-1][1]
                if math.dist(p,q) < .22:
                    self.last = self.message = None
            if self.last is not None and now-self.last >= 1.5 and not self.missing:
                self.missing = True
                event = self.message = "Pessoa não localizada na piscina · verifique agora"
            if self.last is not None and now-self.last > 16:
                self.last = self.message = None
        if len(people)==1:
            self.history.append((now,people[0]))
        elif people:
            self.history.clear()
        return inside, event
