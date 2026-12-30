from zones import contains, validate_zone
import re
from datetime import datetime

import cv2
from vehicles import Traffic, ambiguous
from areas import Pool, legacy, paused, validate_areas, validate_pause



VEHICLES = {"car":"Carro","truck":"Caminhão","bus":"Ônibus","motorcycle":"Moto"}


def settings(camera):
    default = "area" if camera["id"] <= 2 else "fall"
    return {
        "mode": camera.get("mode", default),
        "zone": camera.get("zone", [0, 0, 1, 1]),
        "vehicle_zone": camera.get("vehicle_zone"),
        "areas": camera.get("areas", legacy(camera.get("zone",[0,0,1,1]),camera.get("vehicle_zone"))),
        "pause": camera.get("pause"),
        "fall_ai": camera.get("fall_ai",True),
        "fall_level": camera.get("fall_level","high"),
        "vehicle_ai": camera.get("vehicle_ai",False),
        "record_vehicles": camera.get("record_vehicles", False),
        "begin": camera.get("begin", "00:00"),
        "end": camera.get("end", "00:00"),
        "dwell": camera.get("dwell", 3),
    }


def validate(config):
    if config["mode"] not in ("area", "vehicle", "fall"):
        raise ValueError
    for key in ("begin", "end"):
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", config[key]):
            raise ValueError
    if type(config["dwell"]) is not int or not 1 <= config["dwell"] <= 300:
        raise ValueError
    validate_zone(config["zone"])
    validate_areas(config["areas"])
    validate_pause(config["pause"])
    if config["vehicle_zone"] is not None:
        validate_zone(config["vehicle_zone"])
    if config.get("fall_level","high") not in ("low","medium","high"):
        raise ValueError
    if type(config.get("fall_ai",True)) is not bool:
        raise ValueError
    if type(config["record_vehicles"]) is not bool or type(config.get("vehicle_ai",False)) is not bool:
        raise ValueError


def scheduled(begin, end, clock):
    if begin == end:
        return True
    if begin < end:
        return begin <= clock < end
    return clock >= begin or clock < end


def near_vehicle(person, car):
    x, y, right, bottom = person
    left, top, far, base = car
    margin = (far - left) * .12
    return (right >= left - margin and x <= far + margin
            and bottom >= top and y <= base and bottom <= base + (base - top) * .4)


class AreaMonitor:
    def __init__(self, camera, registry=None, child=False):
        self.config = settings(camera)
        self.legacy_input = "areas" not in camera
        self.traffic = Traffic(camera, registry)
        self.rules = []
        if not child:
            for item in self.config["areas"]:
                zone, kind = item["zone"], item["kind"]
                if kind == "person":
                    rule = AreaMonitor(dict(camera, zone=zone), child=True)
                elif kind == "vehicle":
                    rule = Traffic(camera, registry)
                else:
                    rule = Pool(zone)
                self.rules.append((item, rule))
        self.event = None
        self.last_probe = -10
        self.reset()

    def reset(self):
        self.messages = []
        self.area_states = {}
        self.alert_text = ""
        self.pause_name = ""
        for item,rule in self.rules:
            if item["kind"] == "person":
                rule.reset()
            elif item["kind"] == "vehicle":
                rule.clear_guard()
            else:
                rule.reset()
        self.traffic.clear_guard()
        self.alerted = False
        self.low_since = None
        self.last_seen = None

    def update(self, people, cars, now, clock):
        self.event = None
        config = self.config
        if not scheduled(config["begin"], config["end"], clock):
            self.reset()
            return "Fora do horário"
        vehicle = config["mode"] == "vehicle" and not config["vehicle_zone"]
        inside = [p for p in people if contains(config["zone"], p)]
        match = any(near_vehicle(p, car) for p in inside for car in cars) if vehicle else inside
        if self.last_seen is not None and now - self.last_seen > 1:
            self.alerted = False
            self.last_seen = self.low_since = None
        if not match:
            return "Pessoa na área" if inside else "Área livre"
        self.last_seen = now
        if self.low_since is None:
            self.low_since = now
        label = "Pessoa próxima ao veículo" if vehicle else "Pessoa na área"
        if not self.alerted and now - self.low_since >= config["dwell"]:
            self.alerted = True
            self.event = label
        return label

    def probe_vehicle(self, model, image, height=800):
        # Margens para veículos cortados pela borda do DVR. Reverter para o quadro original.
        from vision_runtime import mp
        view = cv2.resize(image, (960, height))
        padded = cv2.copyMakeBorder(view, 0, 500, 250, 250, cv2.BORDER_CONSTANT, value=(114,114,114))
        frame = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(padded, cv2.COLOR_BGR2RGB))
        for item in model.detect(frame).detections:
            category = item.categories[0]
            if category.category_name == "person" or category.score < .4:
                continue
            b = item.bounding_box
            box = (max(0,(b.origin_x-250)/960), max(0,b.origin_y/height),
                   min(1,(b.origin_x+b.width-250)/960), min(1,(b.origin_y+b.height)/height))
            if box[2] > box[0] and box[3] > box[1]:
                yield (VEHICLES[category.category_name], box)

    def evaluate(self, people, objects, now, date, image, original=None, model=None):
        clock = date.strftime("%H:%M")
        config = self.config
        self.pause_name = config["pause"]["name"] if paused(config["pause"],date) else ""
        enabled = not self.pause_name and scheduled(config["begin"],config["end"],clock)
        self.message_kinds = {}
        self.messages, self.area_states = [], {}
        alarms, warnings, marked, active = [], [], set(), []
        raw = image if original is None else original
        cars = [box for _,box in objects]
        extras = None
        for item,rule in self.rules:
            name, zone, kind = item["name"], item["zone"], item["kind"]
            event = alert = warning = None
            status = "Ativa"
            if kind == "pool":
                inside,event = rule.update(people, now)
                marked.update(inside)
                alert = rule.message
                status = "Visão perdida · confira a piscina" if rule.missing else "Piscina · experimental"
            elif not enabled:
                if kind == "vehicle":
                    rule.clear_guard()
                else:
                    rule.reset()
                status = "Pausada"
            elif kind == "person":
                if self.legacy_input:
                    zone = rule.config["zone"] = config["zone"]
                label = rule.update(people,cars,now,clock)
                event = rule.event
                if rule.low_since is not None:
                    warning = "Pessoa próxima ao veículo" if label.startswith("Pessoa próxima") else "Pessoa na área"
                    if rule.alerted:
                        alert = warning
                    marked.update(p for p in people if contains(zone,p))
            else:
                options = dict(config,vehicle_zone=zone)
                selected = objects
                if model is not None and not any(rule.in_space(options,box) for box in cars):
                    if extras is None and now-self.last_probe >= .45:
                        self.last_probe = now
                        extras = list(self.probe_vehicle(model,image))
                        if not any(rule.in_space(options,b) for _,b in extras):
                            extras.extend(self.probe_vehicle(model,image,1080))
                    selected = objects + (extras or [])
                rule.process(selected,people,now,image,raw,near_vehicle,options)
                status = "Veículo monitorado" if rule.parked else "Aguardando veículo"
                detail = rule.detail() if rule.parked else ""
                if detail:
                    status += " · " + detail
                marked.update(rule.nearby_people)
                event,warning = rule.guard_event,rule.warning
                if event and detail:
                    event += " · " + detail
                if rule.confirmed:
                    alert = warning
            if event:
                self.message_kinds[name+" · "+event] = kind
                self.messages.append((name+" · "+event, True))
            if alert:
                alarms.append(name+" · "+alert)
            elif warning:
                warnings.append(name+" · "+warning)
            self.area_states[name] = dict(status=alert or warning or status, alert=bool(alert), pending=bool(warning))
        if enabled and (config["record_vehicles"] or config["vehicle_ai"]) and model is not None:
            regions = [item["zone"] for item,_ in self.rules if item["kind"] == "person"]
            moving = [(kind,b) for kind,b in objects if any(contains(z,b) for z in regions)]
            active = self.traffic.process(moving,[],now,image,raw,near_vehicle,
                                          dict(config,vehicle_zone=None,zone=[0,0,1,1]))
            if self.traffic.event:
                self.messages.append((self.traffic.event,False))
        self.alerted = bool(alarms)
        self.low_since = now if warnings else None
        self.alert_text = " • ".join(alarms or warnings)
        self.event = self.messages[0][0] if self.messages else None
        state = self.alert_text or ("Área livre" if enabled else "Fora do horário")
        if not self.alert_text and self.pause_name:
            state = "Pausa · " + self.pause_name
        if active and state == "Área livre":
            state = active[0][0] + " em movimento"
        if not self.alert_text and any(rule.missing for item,rule in self.rules if item["kind"]=="pool"):
            state = "Visão perdida · confira a piscina"
        elif not self.alert_text and state in ("Área livre","Fora do horário") and any(
                item["kind"]=="pool" for item,rule in self.rules):
            state = "Piscina · sem detecção atual"
        return state,active,marked

    def analyze(self, model, image, now, frame, original=None):
        height, width = image.shape[:2]
        people, cars = [], []
        objects, candidates = [], []
        if frame is None:
            people = [(.4, .25, .58, .85)] if now % 12 < 8 else []
            cars = [(.55, .48, .95, .86)]
            objects = [("Carro", cars[0])]
        else:
            for detection in model.detect(frame).detections:
                category = detection.categories[0].category_name
                score = detection.categories[0].score
                box = detection.bounding_box
                bounds = (box.origin_x / width, box.origin_y / height,
                          (box.origin_x + box.width) / width, min(1, (box.origin_y + box.height) / height))
                if category == "person" and score >= .48:
                    candidates.append((bounds, score))
                elif category == "motorcycle" or (category in ("car", "truck", "bus") and score >= .38):
                    objects.append((VEHICLES[category], bounds))
                    cars.append(bounds)
            bikes = [t.box for t in self.traffic.tracks if t.kind == "Moto" and now-t.seen < 1]
            bikes.extend(box for kind, box in objects if kind == "Moto")
            people = [p for p, score in candidates if not ambiguous(p, score, bikes)]
        state, active, marked = self.evaluate(people, objects, now, datetime.now(), image, original,
                                               model if frame is not None else None)
        colors = {"Pessoa": (100, 240, 180), "Moto": (34, 150, 255), "Carro": (255, 166, 48),
                  "Caminhão": (220,100,190), "Ônibus": (90,190,245)}
        for kind, (x, y, r, b), action in active + [("Pessoa", p, "") for p in people]:
            color = colors[kind]
            person = (x,y,r,b)
            if kind == "Pessoa" and person in marked:
                color = (30, 30, 255)
            corner = max(0, int(x * width)), max(0, int(y * height))
            cv2.rectangle(image, corner, (int(r * width), int(b * height)), color, 2)
            cv2.putText(image, {"Caminhão":"Caminhao","Ônibus":"Onibus"}.get(kind,kind) + (" + pessoa" if action == "Possível interação" else ""),
                        (corner[0], max(17, corner[1]-5)), cv2.FONT_HERSHEY_SIMPLEX, .55, color, 2)
        return state
