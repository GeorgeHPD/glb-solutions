import math
from collections import deque


def joint_angle(a, b, c, aspect):
    first = ((a[0] - b[0]) * aspect, a[1] - b[1])
    second = ((c[0] - b[0]) * aspect, c[1] - b[1])
    length = math.hypot(*first) * math.hypot(*second)
    if length < 1e-6:
        return None
    cosine = (first[0] * second[0] + first[1] * second[1]) / length
    return math.degrees(math.acos(max(-1, min(1, cosine))))


class PresenceGuard:
    """Require independent, spatially consistent person detections before tracking a pose."""

    def __init__(self):
        self.dim = False
        self.scanned = self.confirmed = self.hit = -100
        self.people = []
        self.vehicles = []
        self.center = self.candidate = None
        self.hits = 0
        self.edge_history = deque()
        self.box_history = deque()
        self.descent = False
        self.standing = False

    def scan(self, model, frame, shape, now, brightness, variation):
        self.dim = brightness < 60 or variation < 18
        if now - self.scanned < .24:
            return
        self.scanned = now
        self.people, self.vehicles = [], []
        h,w = shape[:2]
        for item in model.detect(frame).detections:
            label = item.categories[0]
            b = item.bounding_box
            box = (b.origin_x/w, b.origin_y/h, (b.origin_x+b.width)/w, (b.origin_y+b.height)/h)
            if label.category_name == "person":
                self.people.append((box,label.score))
            elif label.score >= .45:
                self.vehicles.append(box)

        self.track_boxes(now, w/h)

    def track_boxes(self, now, aspect):
        """Independent fallback when pose estimation loses joints during a drop."""
        self.descent = self.standing = False
        history = self.box_history
        while history and now-history[0][0] > 3.4:
            history.popleft()
        people = [p for p in self.people if p[1]>=.30]
        if len(people) > 1:
            history.clear()
            self.edge_history.clear()
            return
        if not people:
            return
        (x,y,r,b), score = people[0]
        cx, cy = (x+r)/2, (y+b)/2
        # When a previously observed reclining person slips beyond the lower
        # edge, the visible height shrinks and the person score often drops.
        if not self.dim and not self.vehicles and score >= .30:
            self.edge_history.append((now,cx,y,b,score,(r-x)*aspect))
            while self.edge_history and now-self.edge_history[0][0]>4.6:
                self.edge_history.popleft()
        if score < (.72 if self.dim else .52) or any(
                self.contains(box,(cx,cy)) for box in self.vehicles):
            return
        height, width = b-y, (r-x)*aspect
        if min(width,height) < .07:
            return
        upright = height >= .27 and height > width*1.32
        low = width > height*1.12 and b >= .60
        history.append((now,cx,cy,height,b,upright,low))
        if len(history)<3:
            return
        recent = list(history)[-3:]
        if any(curr[0]-prev[0] > .55 for prev,curr in zip(recent,recent[1:])):
            return
        self.standing = all(p[5] for p in recent)
        if not all(p[6] for p in recent) or now-recent[0][0] < .45:
            return
        start = recent[0][0]
        for t,px,py,h,base,up,_ in history:
            if not up or not 0 < start-t <= 1.65:
                continue
            stable = [p for p in history if p[5] and 0 <= t-p[0] <= .95
                      and abs(p[1]-px)*aspect < .25*h and abs(p[2]-py)<.14*h]
            if len(stable)<3 or t-stable[0][0]<.45:
                continue
            if all(abs(p[1]-px)*aspect < .85*h and p[2]-py>=.29*h
                   and p[4]>=base-.07*h and p[3]<.78*h for p in recent):
                self.descent = True
                history.clear()
                return

    @staticmethod
    def contains(box, point, margin=0):
        x,y,r,b = box
        return (x-margin*(r-x) <= point[0] <= r+margin*(r-x)
                and y-margin*(b-y) <= point[1] <= b+margin*(b-y))

    def accept(self, torso, landmarks, now, shape):
        h,w = shape[:2]
        a,b = torso
        center = ((a[0]+b[0])/2,(a[1]+b[1])/2)
        length = math.hypot((a[0]-b[0])*w/h, a[1]-b[1])
        if length < .035 or sum(landmarks[i][2] >= .5 for i in (11,12,23,24)) < 2:
            return False
        vehicle = any(self.contains(box,center) for box in self.vehicles)
        threshold = .76 if vehicle else (.60 if self.dim else .48)
        match = any(score >= threshold and all(self.contains(box,p,.12) for p in torso)
                    for box,score in self.people)
        # Repeated poses over a single cached object detection count only once.
        if match and self.scanned != self.hit:
            nearby = self.candidate and math.dist(center,self.candidate) < max(.10,length)
            self.hits = self.hits+1 if nearby and self.scanned-self.hit <= .85 else 1
            self.candidate, self.hit = center,self.scanned
            continuing = (not self.dim and not vehicle and now-self.confirmed <= 2.2
                          and math.dist(center,self.center) < min(.25,max(.1,length)))
            if continuing or self.hits >= (3 if self.dim or vehicle else 2):
                self.confirmed = now
                self.center = center
        # Briefly follow a confirmed person through a descent even if the person
        # classifier loses a horizontal body. Unmatched poses cannot renew this.
        if now-self.confirmed <= 2.2 and math.dist(center,self.center) < min(.46,max(.14,1.6*length)):
            self.center = center
            return True
        return False

    def summary(self):
        parts = ["Postura incerta" if self.people else "Nenhuma pessoa detectada"]
        if self.vehicles:
            n = len(self.vehicles)
            parts.append("1 veículo" if n == 1 else f"{n} veículos")
        if self.dim:
            parts.append("Baixa luz ou contraste")
        return " · ".join(parts)


class FallDetector:
    """Classificação temporal experimental para uma pessoa por quadro."""

    def __init__(self):
        self.baselines = deque()
        self.upright = deque()
        self.low_since = None
        self.recovery_since = None
        self.alerted = False
        self.history = deque()
        self.postures = deque(maxlen=5)
        self.last_seen = None
        self.event = None
        self.candidate = None
        self.reported = None
        self.last_low = None
        self.low_duration = 0
        self.seated_since = None
        self.support = deque()
        self.slide = None
        self.return_height = None
        self.box_recovery = None
        self.reclining_time = -100
        self.reclining_height = None

    def edge_slide(self, presence, now):
        samples = list(presence.edge_history)
        if len(samples)<5 or now-samples[-1][0]>.35 or presence.dim or presence.vehicles:
            return None
        recent = samples[-2:]
        start = recent[0][0]
        if not .24 <= now-start <= 1.25 or not all(
                bottom>.95 and top>.59 and width>1.15*(bottom-top)
                for _,_,top,bottom,_,width in recent):
            return None
        stable = [s for s in samples[:-2] if 0<start-s[0]<=3.7 and s[4]>=.44
                  and s[5]>s[3]-s[2] and all(
                      p[2]-s[2]>.16 and abs(p[1]-s[1])<.42 and p[3]-p[2]<.76*(s[3]-s[2])
                      for p in recent)]
        if len(stable)<3 or stable[-1][0]-stable[0][0]<.45 or start-stable[-1][0]>3:
            return None
        if max(p[2] for p in stable)-min(p[2] for p in stable)>.12:
            return None
        if now-self.reclining_time<=3.5 and start-stable[-1][0]<=2.25:
            return self.reclining_height
        # Without reliable joints, require a third intermediate detection on
        # the downward path, plus a clear horizontal displacement.
        first = stable[-1]
        if (now-start>=.5 and max(p[4] for p in stable)>=.5 and
                abs(samples[-1][1]-first[1])>.15 and
                any(first[0]<t<start and first[2]+.06<top<recent[0][2] and
                    abs(x-first[1])<.30 and score>=.48 for t,x,top,_,score,_ in samples)):
            return (first[2]+first[3])/2
        return None

    def check_boxes(self, presence, now, torso):
        if torso and not self.alerted and self.candidate=="Deitado":
            self.reclining_height = (torso[0][1]+torso[1][1])/2
            self.reclining_time = now
        edge = None if self.alerted else self.edge_slide(presence,now)
        if self.alerted:
            if not torso and presence.standing and now-presence.scanned<.4:
                if self.box_recovery is None:
                    self.box_recovery = now
                elif now-self.box_recovery >= 1:
                    self.alerted = False
                    self.return_height = None
                    self.event = "Retorno à postura vertical"
                    self.box_recovery = None
            else:
                self.box_recovery = None
        elif edge is not None or (presence.descent and now-presence.scanned < .4):
            presence.edge_history.clear()
            if edge is not None:
                self.return_height = min(.80,edge+.06)
            self.event = "Possível queda"
            self.alerted = True
            self.low_since = self.slide = self.recovery_since = None
            self.support.clear()
            self.baselines.clear()
        presence.descent = False

    def support_drop(self, now, shoulder, hip, length, posture):
        """Look for a second descent from a stable seated or recumbent position."""
        while self.support and now-self.support[0][0] > 2.1:
            self.support.popleft()
        sy,hy = shoulder[1],hip[1]
        if self.slide:
            start, last, base, limit = self.slide
            if now-last > .55 or hy < limit or (sy+hy)/2 < base+.10:
                self.slide = None
            else:
                self.slide = (start,now,base,limit)
                if now-start >= .65:
                    self.return_height = base+.075
                    self.slide = None
                    self.support.clear()
                    return True
        if self.slide is None and hy >= .80:
            # Require several samples at a stable height before the drop.
            for t,y,h,scale,x in self.support:
                if (now-t > 1.55 or hy-h < max(.14,.62*scale) or sy-y < max(.105,.42*scale)
                        or abs(hip[0]-x) > .43):
                    continue
                stable = [a for a,b,c,_,u in self.support if 0 <= t-a <= .85
                          and abs(h-c)<.05 and abs(y-b)<.06 and abs(x-u)<.12]
                if len(stable)>=3 and t-stable[0]>=.38:
                    self.slide = (now,now,(y+h)/2,h+max(.105,.47*scale))
                    break
        if posture in ("Sentado","Deitado") and length >= .08:
            self.support.append((now,sy,hy,length,hip[0]))
        return False

    def update(self, torso, timestamp, aspect, landmarks=None, face=False, warning=None):
        self.event = None
        if self.last_seen is not None and timestamp - self.last_seen > 1.1:
            self.support.clear()
            self.slide = None
            self.baselines.clear()
            self.upright.clear()
            self.last_seen = None
            self.seated_since = None
            self.low_since = None
            self.history.clear()
            self.postures.clear()
            self.recovery_since = None
        if self.low_since is not None and timestamp - self.last_low > .5:
            self.low_since = None
        if self.slide and timestamp-self.slide[1] > .55:
            self.slide = None
        if torso is None:
            self.recovery_since = None
            state = "Corpo parcialmente visível" if landmarks else "Nenhuma pessoa detectada"
            if face:
                state = "Rosto visível"
            return self.observe(warning or state, timestamp)

        self.last_seen = timestamp
        shoulder, hip = torso
        dx = abs(shoulder[0] - hip[0]) * aspect
        dy = abs(shoulder[1] - hip[1])
        length = max(math.hypot(dx, dy), 0.04)
        center = (shoulder[1] + hip[1]) / 2
        horizontal = dx > 1.2 * dy
        vertical = shoulder[1] < hip[1] and dy > 1.15 * dx
        while self.baselines and timestamp - self.baselines[0][0] > 1.5:
            self.baselines.popleft()

        if vertical:
            posture = self.leg_posture(landmarks, hip, length, timestamp, aspect)
        else:
            self.history.clear()
            posture = "Deitado" if horizontal else "Inclinando"

        # Sitting for a sustained interval breaks the standing-to-floor transition.
        if posture == "Sentado":
            if self.seated_since is None:
                self.seated_since = timestamp
            if timestamp - self.seated_since >= .55:
                self.baselines.clear()
                self.upright.clear()
        else:
            self.seated_since = None
        while self.upright and timestamp-self.upright[0][0] > .9:
            self.upright.popleft()
        if vertical and posture != "Sentado":
            # Reject brief, unstable upright estimates when entering the frame.
            self.upright.append((timestamp,center))
            consistent = [t for t,y in self.upright if abs(center-y) < .35*length]
            if len(consistent)>=3 and timestamp-consistent[0] >= .45:
                self.baselines.append((timestamp, center, length, hip[1]))
        if self.alerted:
            recovered = (vertical and posture != "Sentado" if self.return_height is None
                         else center < self.return_height)
            if recovered:
                if self.recovery_since is None:
                    self.recovery_since = timestamp
                elif timestamp - self.recovery_since >= 1:
                    self.alerted = False
                    self.event = "Retorno à postura vertical" if self.return_height is None else "Retorno à altura anterior"
                    self.return_height = None
                    self.baselines.clear()
                    self.upright.clear()
            else:
                self.recovery_since = None
        elif self.support_drop(timestamp, shoulder, hip, length, posture):
            self.alerted = True
            self.low_since = self.recovery_since = None
            self.event = "Possível queda"
        elif horizontal or (not vertical and dx >= .90 * dy and dx > .025):
            # A diagonal torso requires a larger drop than a horizontal torso.
            if self.low_since is None:
                for _, previous, scale, hip_y in self.baselines:
                    min_drop, min_hip = (.60,.17) if horizontal else (.90,.35)
                    if center - previous >= min_drop * scale and hip[1] - hip_y >= min_hip * scale:
                        self.low_since = timestamp
                        self.last_low = timestamp
                        self.low_duration = 0
                        self.low_limit = previous + 0.5 * scale
                        break
            if self.low_since is not None:
                if center < self.low_limit:
                    self.low_since = None
                else:
                    # A single frame after a gap cannot count as a sustained posture.
                    self.low_duration += min(.25, timestamp-self.last_low)
                    self.last_low = timestamp
                if self.low_since is not None and self.low_duration >= .70:
                    self.alerted = True
                    self.slide = None
                    self.support.clear()
                    self.low_since = None
                    self.recovery_since = None
                    self.event = "Possível queda"
        elif self.low_since is not None and center < self.low_limit:
            self.low_since = None
        return self.observe(self.smooth(posture, timestamp), timestamp)

    def observe(self, state, now):
        if self.candidate != state:
            self.candidate = state
            self.since = now
        if self.event:
            self.reported = state
        elif state != self.reported and now - self.since >= 0.65:
            if self.low_since is None and self.slide is None and not self.alerted:
                self.reported = state
                if state not in ("Inclinando", "Nenhuma pessoa detectada", "Corpo parcialmente visível"):
                    self.event = state
        return state

    def leg_posture(self, landmarks, hip, length, timestamp, aspect):
        if landmarks is None:
            return "Em pé"
        angles = []
        feet = []
        thigh_vertical = []
        for indices in ((23, 25, 27), (24, 26, 28)):
            points = [landmarks[index] for index in indices]
            if not all(point[2] >= 0.45 for point in points):
                continue
            thigh_vertical.append((points[1][1] - points[0][1]) / length)
            angle = joint_angle(*points, aspect)
            if angle is not None:
                angles.append(angle)
            ankle = points[2]
            feet.append(((ankle[0] - hip[0]) * aspect / length,
                         (ankle[1] - hip[1]) / length))

        if not angles:
            self.history.clear()
            return "Postura vertical"

        if sum(angles) / len(angles) < 135 or max(thigh_vertical) < 0.32:
            self.history.clear()
            return "Sentado"
        self.history.append((timestamp, feet))
        while self.history and timestamp - self.history[0][0] > 0.9:
            self.history.popleft()
        if len(feet) == 2 and len(self.history) >= 4:
            # Compare the feet to each other to suppress camera shake.
            strides = [(left[0] - right[0], left[1] - right[1])
                       for _, pair in self.history if len(pair) == 2
                       for left, right in [pair]]
            if len(strides) >= 3 and max(math.dist(strides[0], step) for step in strides) > 0.32:
                return "Andando"
        return "Em pé"

    def smooth(self, posture, timestamp):
        self.postures.append((timestamp, posture))
        while self.postures and timestamp - self.postures[0][0] > 0.5:
            self.postures.popleft()
        labels = [label for _, label in self.postures]
        return max(reversed(labels), key=labels.count)
