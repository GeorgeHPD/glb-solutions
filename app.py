import ipaddress
import json
import os
import queue
import re
import secrets
import socket
import threading
import time
import urllib.request
from contextlib import ExitStack
import monitor
import fall_ai
import captures
import performance
from collections import deque
import areas
from visits import Registry
from pathlib import Path
from camera_audio import rtsp_url, audio_packets
import access
import updates
from suggestions import Suggestions
import camera_store
from xml.etree import ElementTree

os.environ.setdefault("OPENCV_LOG_LEVEL", "SILENT")
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

import cv2
from vision_runtime import mp
import numpy as np
from flask import Flask, Response, jsonify, render_template, request, g
from hmac import compare_digest

from detector import FallDetector, PresenceGuard
from rtsp_reader import LatestFrame, green_artifact
from telegram import Alerts
from wa_alerts import WhatsApp
from usb_cameras import list_usb_cameras, open_usb_camera

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
data_dir = Path(os.environ.get("MONITOR_DATA", "data"))
data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
accounts = access.install(app, data_dir)
updates.install(app)
suggestions = Suggestions(data_dir)
suggestions.install(app)
alerts = Alerts(data_dir)
whatsapp = WhatsApp(data_dir)
registry = Registry(data_dir)
config_file = data_dir / "cameras.json"
lock = threading.RLock()
event_file = data_dir / "events.json"
events = json.loads(event_file.read_text(encoding="utf-8")) if event_file.exists() else []
event_error = False
archive = captures.Archive(data_dir)
workers = {}
model_lock = threading.Lock()
model_url = ("https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
             "pose_landmarker_lite/float16/1/pose_landmarker_lite.task")


def create_pose():
    model_file = data_dir / "pose_landmarker_lite.task"
    with model_lock:
        if not model_file.exists():
            with urllib.request.urlopen(model_url, timeout=60) as response:
                model = response.read()
            temporary = model_file.with_suffix(".tmp")
            temporary.write_bytes(model)
            os.replace(temporary, model_file)
        model = model_file.read_bytes()
    options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_buffer=model),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,
        min_pose_detection_confidence=0.4,
        min_pose_presence_confidence=0.4,
        min_tracking_confidence=0.4,
    )
    return mp.tasks.vision.PoseLandmarker.create_from_options(options)


def create_auxiliary(kind):
    paths = {"objects": "object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite",
             "face": "face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite"}
    path = data_dir / (kind + ".tflite")
    with model_lock:
        if not path.exists():
            url = "https://storage.googleapis.com/mediapipe-models/" + paths[kind]
            with urllib.request.urlopen(url, timeout=60) as response:
                temporary = path.with_suffix(".tmp")
                temporary.write_bytes(response.read())
                os.replace(temporary, path)
        base = mp.tasks.BaseOptions(model_asset_buffer=path.read_bytes())
    vision = mp.tasks.vision
    if kind == "face":
        options = vision.FaceDetectorOptions(base_options=base, min_detection_confidence=.6)
        return vision.FaceDetector.create_from_options(options)
    options = vision.ObjectDetectorOptions(base_options=base, score_threshold=.28,
                                           category_allowlist=["person", "car", "truck", "bus", "motorcycle"])
    return vision.ObjectDetector.create_from_options(options)


def defaults():
    return [
        {"id": i, "name": f"Câmera {i}", "type": "simulation" if i == 1 else "usb",
         "device": i - 1, "host": "", "port": 554, "stream": "stream1",
         "username": "", "password": "", "enabled": i == 1}
        for i in range(1, 5)
    ]


migrate = False
if config_file.exists():
    cameras, migrate = camera_store.load(config_file)
else:
    cameras = defaults()


for camera in cameras:
    camera.update(monitor.settings(camera))


def save():
    camera_store.store(config_file,cameras)


def camera_for(camera_id):
    return next((camera for camera in cameras if camera["id"] == camera_id), None)


def public_camera(camera):
    if not g.account[1]:
        return {key: camera[key] for key in ("id","name","type","mode","zone","vehicle_zone","areas","group","pause",
                                             "channel","subtype","begin","end","dwell") if key in camera}
    return {**{key: value for key, value in camera.items() if key not in ("password", "channel_zones")},
            "has_password": bool(camera.get("password"))}


def clean_captures():
    with lock:
        try:
            archive.prune(events)
        except OSError:
            app.logger.warning("Falha na limpeza das capturas")


@app.get("/api/captures/<key>")
def capture_alert(key):
    with lock:
        event=next((e for e in events if e.get("capture")==key),None)
        photo=archive.read(event) if event else None
    if photo is None:
        return Response(status=404)
    return Response(photo,mimetype="image/jpeg")


def record_event(camera, message, alarm=False, photo=None, connection=False, kind=None):
    global event_error
    simulation = camera["type"] == "simulation"
    event = {"time": time.strftime("%d/%m/%Y %H:%M:%S"), "id": camera["id"],
             "camera": camera["name"], "message": message, "simulation": simulation, "alarm": alarm, "mode": camera["mode"]}
    if camera["type"] == "intelbras":
        event["channel"] = camera["channel"]
    with lock:
        if alarm and not simulation:
            event["alert_id"]=secrets.token_hex(16)
            if photo:
                try:
                    archive.store(event["alert_id"], photo)
                    event.update(capture=event["alert_id"],expires=time.time()+captures.TTL)
                except (OSError,RuntimeError,ValueError):
                    app.logger.warning("Falha ao arquivar captura de alerta")
        events.insert(0, event)
        expired=events[200:]
        del events[200:]
        if any(e.get("capture") for e in expired):
            clean_captures()
        try:
            temporary = event_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(events, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, event_file)
            event_error = False
        except OSError:
            event_error = True
            app.logger.exception("Falha ao gravar histórico")
    alerts.dispatch(event, photo, connection)
    category = "fall" if camera["mode"]=="fall" else kind
    whatsapp.dispatch(dict(event,kind=category),photo,connection)


@app.get("/api/whatsapp/qr")
def whatsapp_qr():
    with whatsapp.bridge.lock:
        code = whatsapp.bridge.qr
    return Response(code, mimetype="image/png") if code else Response(status=404)


@app.route("/api/whatsapp",methods=["GET","POST"])
def whatsapp_settings():
    try:
        if request.method=="GET":
            return jsonify(whatsapp.snapshot())
        with lock:
            ids = {camera["id"] for camera in cameras}
        return jsonify(whatsapp.setup(request.get_json(),ids))
    except (OSError,RuntimeError,camera_store.InvalidToken):
        return jsonify(error="Confira as dependências, permissões e a chave do WhatsApp."),503
    except ValueError as error:
        return jsonify(error=str(error)),400


@app.route("/api/telegram", methods=["GET","POST"])
def telegram_settings():
    try:
        if request.method == "GET":
            return jsonify(alerts.setup())
        body = request.get_json()
        if not isinstance(body, dict):
            return jsonify(error="Dados inválidos."),400
        with lock:
            ids = {camera["id"] for camera in cameras}
            snapshot = None
            if body.get("action")=="test_photo":
                cid=body.get("camera")
                worker=workers.get(cid) if type(cid) is int else None
                if (not worker or worker.camera["type"]=="simulation" or not worker.frame
                        or not isinstance(body.get("ids"),list) or cid not in body["ids"]
                        or time.monotonic()-worker.last_frame>3):
                    return jsonify(error="Escolha uma câmera real ao vivo entre as marcadas."),400
                snapshot=worker.frame
        return jsonify(alerts.setup(body, ids, snapshot))
    except (OSError, RuntimeError, camera_store.InvalidToken):
        return jsonify(error="Confira a chave e as permissões do serviço."),503
    except ValueError as error:
        return jsonify(error=str(error)),400


@app.post("/api/backup")
def backup_settings():
    body = request.get_json()
    if not isinstance(body, dict):
        return jsonify(error="Dados inválidos."), 400
    try:
        with lock, alerts.lock, whatsapp.lock:
            if body.get("action") == "export":
                content = dict(format="glb-settings-1", cameras=cameras, routes=alerts.load(), whatsapp=whatsapp.load())
                data = camera_store.cipher(create=True).encrypt(json.dumps(content).encode())
                if len(data) > 1900000:
                    return jsonify(error="Configuração excede o limite de restauração."), 413
                return jsonify(backup=data.decode())
            archive = body.get("backup")
            if body.get("action") != "restore" or not isinstance(archive, str):
                raise ValueError
            content = json.loads(camera_store.cipher().decrypt(archive.encode()))
            if content["format"] != "glb-settings-1":
                raise ValueError
            restored = content["cameras"]
            for camera in restored:
                camera.update(monitor.settings(camera))
                monitor.validate(camera)
            routes = [dict(route, enabled=False) for route in content["routes"]]
            previous_wa = whatsapp.load()
            restored_wa = [dict(route,enabled=False) for route in content.get("whatsapp",previous_wa)]
            previous = alerts.load()
            alerts.store(routes)
            try:
                if previous_wa or restored_wa:
                    whatsapp.store(restored_wa)
                camera_store.store(config_file, restored)
            except Exception:
                alerts.store(previous)
                if whatsapp.config is not previous_wa:
                    whatsapp.store(previous_wa)
                raise
            for cid in list(workers):
                stop_camera(cid, persist=False)
            whatsapp.pending.clear()
            whatsapp.last.clear()
            whatsapp.status.clear()
            alerts.pending.clear()
            alerts.last.clear()
            alerts.status.clear()
            cameras[:] = restored
            restore_cameras()
            return jsonify(ok=True)
    except (ValueError, KeyError, TypeError, camera_store.InvalidToken):
        return jsonify(error="Arquivo inválido ou criado com outra chave."), 400
    except (OSError, RuntimeError):
        return jsonify(error="Confira a chave e as permissões do serviço."), 503


class CameraWorker:
    def __init__(self, camera):
        self.camera = camera.copy()
        self.stop_event = threading.Event()
        self.last_jpeg = self.stream_until = 0
        self.frame = None
        self.frame_ready = threading.Condition(lock)
        self.resolution = ""
        self.status = "Conectando"
        self.motion = 0
        self.alerted = False
        self.pending = False
        self.area_states = {}
        self.alert_text = self.pause_name = ""
        self.timestamps = deque(maxlen=50)
        self.last_frame = 0
        self.offline = False
        self.review_status = ""
        self.frames = queue.Queue(maxsize=1)
        self.token = secrets.token_urlsafe(32) if camera["type"] == "browser" else None
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()
        if self.camera["type"] in ("rtsp","intelbras","usb"):
            threading.Thread(target=self.watch,daemon=True).start()

    def watch(self):
        started = time.monotonic()
        while not self.stop_event.wait(3):
            with lock:
                if self.stop_event.is_set():
                    return
                self.check_signal(time.monotonic() - (self.last_frame or started))

    def needs_jpeg(self,now,messages):
        # Keep analysis at full rate. Only throttle unobserved previews.
        return (not self.frame or now<self.stream_until or now-self.last_jpeg>=.5
                or any(alarm for _,alarm in messages))

    def check_signal(self, gap):
        if not self.offline and gap >= 60:
            self.offline = True
            record_event(self.camera, "Câmera offline há pelo menos 60 s", False, None, True)
        elif self.offline and gap < 10:
            self.offline = False
            record_event(self.camera, "Câmera online novamente", False, None, True)

    def run(self):
        area = self.camera["mode"] != "fall"
        network = self.camera["type"] not in ("browser", "usb", "simulation")
        delay = 1
        interrupted = False
        while not self.stop_event.is_set():
            capture = None
            detector = monitor.AreaMonitor(self.camera, registry) if area else FallDetector()
            presence = PresenceGuard()
            review = fall_ai.Review(self.camera.get("fall_level","high")) if not area and self.camera.get("fall_ai",True) and self.camera["type"]!="simulation" else None
            corrupt_since = None
            try:
                camera = self.camera
                simulation = camera["type"] == "simulation"
                browser = camera["type"] == "browser"
                if not simulation and not browser:
                    if camera["type"] == "usb":
                        capture = open_usb_camera(cv2, camera)
                    else:
                        url = rtsp_url(camera)
                        capture = cv2.VideoCapture(url, cv2.CAP_FFMPEG, [
                            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
                            cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000,
                        ])
                    if not capture.isOpened():
                        raise RuntimeError("Falha de conexão")
                    if network:
                        capture = LatestFrame(capture, self.stop_event)
                previous = None
                start = time.monotonic()

                last_timestamp = -1
                with ExitStack() as stack:
                    pose = face = objects = None
                    if not simulation:
                        face = stack.enter_context(create_auxiliary("face"))
                        objects = stack.enter_context(create_auxiliary("objects"))
                        if not area:
                            pose = stack.enter_context(create_pose())
                    last_face = -10
                    face_box = None
                    while not self.stop_event.is_set():
                        now = time.monotonic()
                        cycle_start = now
                        landmarks = None
                        image_warning = None
                        if simulation:
                            image = np.full((480, 640, 3), (35, 45, 38), dtype=np.uint8)
                            phase = (now - start) % 12
                            t = max(0, min(1, (phase - 3) / 0.5)) if phase < 9 else 0
                            shoulder = (0.5 - 0.22 * t, 0.34 + 0.41 * t)
                            hip = (0.5 + 0.04 * t, 0.56 + 0.2 * t)
                            torso = None if area else (shoulder, hip)
                            cv2.putText(image, "SIMULACAO", (20, 35), cv2.FONT_HERSHEY_SIMPLEX,
                                        0.8, (180, 220, 190), 2)
                        else:
                            if browser:
                                try:
                                    image = self.frames.get(timeout=1)
                                except queue.Empty:
                                    if area:
                                        detector.reset()
                                    else:
                                        detector.update(None, time.monotonic(), 1)
                                    with lock:
                                        if review:
                                            review = fall_ai.Review(self.camera.get("fall_level","high"))
                                        self.status = "Aguardando vídeo do navegador"
                                        self.frame = None
                                        self.pending = False
                                    continue
                            else:
                                ok, image = capture.read()
                                if not ok:
                                    raise RuntimeError("Fluxo interrompido")
                            now = time.monotonic()
                            if network and green_artifact(image):
                                if corrupt_since is None:
                                    corrupt_since = now
                                if now - corrupt_since >= 1.5:
                                    raise RuntimeError("Vídeo corrompido")
                                if now - corrupt_since >= 0.3:
                                    with lock:
                                        self.frame = None
                                        self.status = "Aguardando imagem válida do DVR/IP"
                                        self.pending = False
                                    previous = face_box = None
                                continue
                            corrupt_since = None
                            original = image
                            height, width = image.shape[:2]
                            self.resolution = f"{width} × {height}"
                            if width > 960:
                                image = cv2.resize(image, (960, int(height * 960 / width)))
                            torso = None
                            sample = cv2.resize(image, (64, 48))
                            brightness, variation = cv2.meanStdDev(cv2.cvtColor(sample, cv2.COLOR_BGR2GRAY))
                            if brightness[0, 0] < 12 and variation[0, 0] < 12:
                                image_warning = "Imagem muito escura"
                            elif brightness[0, 0] > 245 and variation[0, 0] < 12:
                                image_warning = "Imagem muito clara"
                            result = None
                            if not image_warning:
                                rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                                frame = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                            if not image_warning and not area:
                                presence.scan(objects, frame, image.shape, now, brightness.item(), variation.item())
                                last_timestamp = max(last_timestamp + 1, int(now * 1000))
                                result = pose.detect_for_video(frame, last_timestamp)
                            if result and result.pose_landmarks:
                                points = result.pose_landmarks[0]
                                landmarks = [(point.x, point.y, (point.visibility or 0) if 0 <= point.x <= 1 and 0 <= point.y <= 1 else 0)
                                             for point in points]
                                def midpoint(indices):
                                    visible = [landmarks[i] for i in indices if landmarks[i][2] >= 0.4]
                                    if not visible:
                                        return None
                                    return (sum(p[0] for p in visible) / len(visible),
                                            sum(p[1] for p in visible) / len(visible))
                                shoulder = midpoint((11, 12))
                                hip = midpoint((23, 24))
                                if shoulder and hip:
                                    torso = None if area else (shoulder, hip)
                                if not torso or not presence.accept(torso, landmarks, now, image.shape):
                                    torso = landmarks = None
                        height, width = image.shape[:2]
                        gray = cv2.resize(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (160, 120))
                        motion = 0 if previous is None else min(100, int(
                            np.mean(cv2.absdiff(gray, previous) > 25) * 100))
                        previous = gray
                        if not simulation and not image_warning and (area or not presence.dim) and torso is None and now - last_face >= .25:
                            faces = face.detect(frame).detections
                            face_box = faces[0].bounding_box if faces else None
                            last_face = now
                        visible = not image_warning and (area or not presence.dim) and face_box is not None and now - last_face < .5
                        if visible and torso is None and not area:
                            x, y = face_box.origin_x, face_box.origin_y
                            cv2.rectangle(image, (x, y), (x + face_box.width, y + face_box.height),
                                          (100, 240, 180), 2)
                        if area:
                            if detector.config != monitor.settings(camera):
                                detector = monitor.AreaMonitor(camera, registry)
                            if image_warning:
                                detector.reset()
                                detector.event = None
                                state = image_warning
                            else:
                                state = detector.analyze(objects, image, now, None if simulation else frame,
                                                         None if simulation else original)
                                if state == "Área livre" and visible:
                                    state = "Rosto visível · posição incerta"
                        else:
                            state = detector.update(torso, now, width / height, landmarks, visible, image_warning)
                            if not simulation and not torso and not visible and not image_warning:
                                state = presence.summary()
                            if not simulation and not image_warning:
                                detector.check_boxes(presence, now, torso)
                                if detector.alerted:
                                    state = "Possível queda"
                        ai_alarm = False
                        if review:
                            if image_warning:
                                review = fall_ai.Review(self.camera.get("fall_level","high"))
                            else:
                                evidence = review.observe(now,image,motion,presence,detector,torso)
                                if evidence and not self.stop_event.is_set():
                                    record_event(camera,fall_ai.LABEL,True,evidence)
                                ai_alarm = now < review.alert_until
                        if landmarks:
                            connections = ((11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
                                           (11, 23), (12, 24), (23, 24), (23, 25), (25, 27),
                                           (27, 29), (29, 31), (24, 26), (26, 28), (28, 30), (30, 32))
                            color = (70, 125, 245) if detector.alerted else (215, 210, 65)
                            for a, b in connections:
                                if landmarks[a][2] >= 0.45 and landmarks[b][2] >= 0.45:
                                    start_point = (int(landmarks[a][0] * width), int(landmarks[a][1] * height))
                                    end_point = (int(landmarks[b][0] * width), int(landmarks[b][1] * height))
                                    cv2.line(image, start_point, end_point, color, 3, cv2.LINE_AA)
                        if torso:
                            points = [(int(x * width), int(y * height)) for x, y in torso]
                            color = (80, 130, 255) if detector.alerted else (130, 240, 165)
                            cv2.line(image, *points, color, 4)
                            for point in points:
                                cv2.circle(image, point, 6, color, -1)
                        messages = detector.messages if area else (
                            [(detector.event, detector.alerted)] if detector.event else [])
                        ok, jpeg = True, None
                        if self.needs_jpeg(now,messages):
                            ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, camera.get("quality",80)])
                            jpeg = encoded.tobytes() if ok else None
                        if not self.stop_event.is_set():
                            for message, alarm in messages:
                                kind = detector.message_kinds.get(message) if area and alarm else None
                                record_event(camera, message, alarm, jpeg if alarm else None, False, kind)
                        if ok:
                            with lock:
                                if jpeg:
                                    self.last_jpeg = now
                                    self.frame = jpeg
                                    self.frame_ready.notify_all()
                                self.status = state
                                self.motion = motion
                                self.area_states = detector.area_states if area else {}
                                self.review_status = review.display(now) if review and not image_warning else ""
                                self.alert_text = detector.alert_text if area else (fall_ai.LABEL if ai_alarm else "")
                                self.pause_name = detector.pause_name if area else ""
                                self.alerted = detector.alerted or ai_alarm
                                self.pending = (detector.low_since is not None or (not area and detector.slide is not None)) and not detector.alerted
                                self.timestamps.append(now)
                                self.last_frame = now
                            delay = 1
                            if interrupted and not self.stop_event.is_set():
                                record_event(camera, "Vídeo restabelecido")
                                interrupted = False
                        self.stop_event.wait(max(.005, .08-(time.monotonic()-cycle_start)))
            except Exception as error:
                if self.stop_event.is_set():
                    break
                app.logger.warning("Câmera %s: %s", self.camera["id"], type(error).__name__)
                with lock:
                    self.status = ("Falha na imagem. Reconectando" if corrupt_since is not None
                                   else "Falha de conexão. Tentando novamente")
                    self.frame = None
                    self.pending = False
                if network and not interrupted:
                    record_event(self.camera, self.status)
                    interrupted = True
            finally:
                if capture is not None:
                    capture.release()
            self.stop_event.wait(delay if network else 5)
            delay = min(10, delay * 2)


def start_camera(camera_id, persist=True):
    with lock:
        if camera_id not in workers:
            worker = CameraWorker(camera_for(camera_id))
            workers[camera_id] = worker
            worker.start()
            record_event(worker.camera, "Câmera iniciada")
            if persist:
                camera_for(camera_id)["enabled"] = True
                save()


def stop_camera(camera_id, persist=True):
    with lock:
        worker = workers.pop(camera_id, None)
        if worker:
            worker.stop_event.set()
            worker.frame_ready.notify_all()
            record_event(worker.camera, "Câmera parada")
        if persist:
            camera_for(camera_id)["enabled"] = False
            save()


def restore_cameras():
    clean_captures()
    archive.schedule(clean_captures)
    whatsapp.bridge.resume()
    if migrate:
        save()
    for camera in cameras:
        if camera["type"] != "browser" and camera.get("enabled", camera["id"] == 1 and camera["type"] == "simulation"):
            start_camera(camera["id"], persist=False)


@app.get("/")
def home():
    return render_template("index.html", username=g.account[0], admin=g.account[1], csrf=g.account[3], version=updates.VERSION)


@app.post("/api/cameras")
def add_camera():
    with lock:
        body = request.get_json()
        if not isinstance(body,dict) or not isinstance(body.get("name"),str) or not 1 <= len(body["name"].strip()) <= 60:
            return jsonify(error="Informe um nome de até 60 caracteres."),400
        source = camera_for(body.get("source")) if type(body.get("source")) is int else None
        camera = defaults()[1]
        # Never reuse a deleted camera's Telegram subscription after history rotates.
        try:
            reserved = alerts.reserved_ids() + whatsapp.reserved_ids()
        except (ValueError, OSError, RuntimeError, camera_store.InvalidToken):
            return jsonify(error="Confira a chave das configurações do Telegram."),503
        camera.update(id=max([0]+reserved+[c["id"] for c in cameras]+[e.get("id",0) for e in events])+1, name=body["name"].strip(),
                      type="simulation", mode="area", device=0)
        if body.get("source") is not None:
            channel = body.get("channel")
            if not source or source["type"] != "intelbras" or type(channel) is not int or not 1 <= channel <= 128:
                return jsonify(error="Confira o DVR e o canal."),400
            camera.update({k:source[k] for k in ("type","host","port","username","password","subtype")})
            camera["channel"] = channel
        camera.update(monitor.settings(camera))
        cameras.append(camera)
        try:
            save()
        except OSError:
            cameras.pop()
            return jsonify(error="Falha ao salvar a câmera."),500
        return jsonify(id=camera["id"]),201


@app.get("/api/performance")
def server_performance():
    report=performance.system_stats(data_dir)
    now=time.monotonic()
    report["model"]=fall_ai.model_status(now)
    with lock:
        report["cameras"]=[performance.camera_stats(c,workers.get(c["id"]),now) for c in cameras]
    for name,sender in (("telegram",alerts),("whatsapp",whatsapp)):
        with sender.lock:
            report[name]=len(sender.pending)
    return jsonify(report)


@app.get("/api/status")
def status():
    with lock:
        camera = camera_for(request.args.get("camera",type=int))
        channel = camera.get("channel") if camera and camera["type"]=="intelbras" else None
        history = [e for e in events if e.get("id")==camera["id"] and e.get("channel")==channel] if camera else []
        if g.account[1]:
            history=[dict(e,photo_ready=bool(e.get("capture") and e.get("expires",0)>time.time()),
                          delivery=alerts.summary(e["alert_id"]),wa_delivery=whatsapp.summary(e["alert_id"]))
                     if "alert_id" in e else e for e in history]
        return jsonify(cameras=[{**public_camera(c), "running": c["id"] in workers,
                                 "resolution": workers[c["id"]].resolution if c["id"] in workers else "",
                                 "status": workers[c["id"]].status if c["id"] in workers else "Desligada",
                                 "live": c["id"] in workers and workers[c["id"]].frame is not None
                                         and time.monotonic() - workers[c["id"]].last_frame < 3,
                                 "pending": c["id"] in workers and workers[c["id"]].pending,
                                 "area_states": workers[c["id"]].area_states if c["id"] in workers else {},
                                 "review_status": workers[c["id"]].review_status if c["id"] in workers else "",
                                 "alert_text": workers[c["id"]].alert_text if c["id"] in workers else "",
                                 "pause_name": workers[c["id"]].pause_name if c["id"] in workers else "",
                                 "alerted": workers[c["id"]].alerted if c["id"] in workers else False,
                                 "motion": workers[c["id"]].motion if c["id"] in workers else 0}
                                for c in cameras], events=history, event_error=event_error, clock=time.strftime("%H:%M %Z"))


@app.get("/api/vehicles")
def vehicles():
    before = request.args.get("before", 2**63-1, type=int)
    with lock:
        camera = camera_for(request.args.get("camera",type=int))
        if not camera:
            return jsonify(error="Selecione uma câmera."),404
        channel = camera.get("channel") if camera["type"]=="intelbras" else None
        camera_id = camera["id"]
    rows = registry.page(max(0, min(before, 2**63-1)), camera_id, channel)
    return jsonify(entries=rows[:30], more=len(rows)>30, state=registry.state)


@app.get("/api/usb-cameras")
def usb_cameras():
    try:
        return jsonify(devices=list_usb_cameras())
    except Exception:
        return jsonify(error="Não foi possível consultar as câmeras USB."), 503


def valid_camera_host(host):
    if re.fullmatch(r"[0-9.]+", host):
        try:
            ipaddress.IPv4Address(host)
            return True
        except ValueError:
            return False
    return 0 < len(host) <= 253 and all(
        re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
        for label in host.split(".")
    )


@app.post("/api/cameras/<int:camera_id>")
def configure(camera_id):
    with lock:
        camera = camera_for(camera_id)
        if camera is None:
            return jsonify(error="Câmera inexistente"), 404
        body = request.get_json()
        if not isinstance(body,dict) or body.get("quality",80) not in (60,80,92):
            return jsonify(error="Qualidade inválida."),400
        name = str(body.get("name", "")).strip()
        kind = body.get("type")
        host = body.get("host", "")
        host = host.strip() if isinstance(host, str) else ""
        try:
            device, port = int(body.get("device", 0)), int(body.get("port", 554))
        except (ValueError, TypeError):
            return jsonify(error="Dispositivo ou porta inválida"), 400
        if not name or len(name) > 60 or kind not in ("usb", "rtsp", "intelbras", "browser", "simulation"):
            return jsonify(error="Nome ou tipo inválido"), 400
        if device < 0 or device > 32 or not 1 <= port <= 65535:
            return jsonify(error="Dispositivo ou porta inválida"), 400
        if kind in ("rtsp", "intelbras") and not valid_camera_host(host):
            return jsonify(error="Endereço inválido. Confira os pontos e os quatro números do IP ou informe um nome de rede válido."), 400
        stream = body.get("stream", "stream1")
        if stream not in ("stream1", "stream2"):
            return jsonify(error="Fluxo inválido"), 400
        try:
            channel = int(body.get("channel", 1))
            subtype = int(body.get("subtype", 0))
        except (ValueError, TypeError):
            return jsonify(error="Canal inválido"), 400
        if not 1 <= channel <= 128 or subtype not in (0, 1):
            return jsonify(error="Canal inválido"), 400
        usb_id = str(body.get("usb_id", ""))
        usb_name = str(body.get("usb_name", ""))
        if kind == "usb" and (not usb_id or not usb_name):
            return jsonify(error="Selecione uma câmera USB detectada."), 400
        options = monitor.settings(camera)
        options.update({key: body[key] for key in options if key in body})
        try:
            monitor.validate(options)
        except (TypeError, ValueError):
            return jsonify(error="Confira a área, o horário e a permanência."), 400
        changed = (host,port,kind) != (camera["host"],camera["port"],camera["type"])
        if changed and kind in ("intelbras","rtsp") and camera.get("password") and not (
                body.get("password") or body.get("clear_password")):
            return jsonify(error="Digite a senha novamente ao mudar de endereço ou fonte."),400
        running = camera_id in workers
        stop_camera(camera_id, persist=False)
        if kind == camera["type"] == "intelbras" and camera["channel"] != channel:
            options.update(channel_areas(camera, channel))
        camera.update(options)
        camera.update(name=name, type=kind, host=host, port=port, device=device, stream=stream, quality=int(body.get("quality",80)),
                      usb_id=usb_id, usb_name=usb_name,
                      channel=channel, subtype=subtype, browser_device=str(body.get("browser_device", "")),
                      username=str(body.get("username", "")),
                      password=("" if body.get("clear_password") else body.get("password") or camera["password"]))
        camera["enabled"] = running and kind != "browser"
        save()
        if camera["enabled"]:
            start_camera(camera_id, persist=False)
        return jsonify(ok=True)


@app.post("/api/groups")
def change_group():
    body = request.get_json()
    if not isinstance(body,dict):
        return jsonify(error="Grupo inválido"),400
    old, new = body.get("group"), body.get("name")
    if not isinstance(old,str) or not isinstance(new,str) or len(new)>48:
        return jsonify(error="Grupo inválido"),400
    new = new.strip()
    with lock:
        groups = {c["group"] for c in cameras if c.get("group")}
        if old and old not in groups:
            return jsonify(error="Grupo não encontrado"),404
        if new != old and any(new.casefold() == name.casefold() for name in groups):
            return jsonify(error="Nome já utilizado"),409
        ids = body.get("ids", [c["id"] for c in cameras if old and c.get("group")==old])
        if (not isinstance(ids,list) or any(type(i) is not int for i in ids)
                or not set(ids).issubset({c["id"] for c in cameras})
                or (new and not ids) or (not old and not new)):
            return jsonify(error="Confira o nome e selecione pelo menos uma câmera."),400
        current = [[c["id"],c.get("group","")] for c in cameras]
        if body.get("previous",current) != current:
            return jsonify(error="A lista mudou. Reabra Grupos e confira a seleção."),409
        for c in cameras:
            if c["id"] in ids and new:
                c["group"] = new
            elif old and c.get("group")==old:
                c["group"] = ""
        try:
            save()
        except OSError:
            for c,(_,group) in zip(cameras,current):
                c["group"] = group
            return jsonify(error="Falha ao salvar"),500
    return jsonify(ok=True)


@app.post("/api/cameras/<int:camera_id>/delete")
def delete_camera(camera_id):
    with lock:
        camera = camera_for(camera_id)
        body = request.get_json()
        if not camera or not isinstance(body,dict) or body.get("name") != camera["name"]:
            return jsonify(error="Confira a câmera selecionada"),409
        index = cameras.index(camera)
        cameras.pop(index)
        try:
            save()
        except OSError:
            cameras.insert(index,camera)
            return jsonify(error="Falha ao salvar"),500
        stop_camera(camera_id,persist=False)
        record_event(camera,"Câmera excluída")
    return jsonify(ok=True)


@app.post("/api/cameras/<int:camera_id>/organization")
def organize(camera_id):
    body = request.get_json()
    if not isinstance(body,dict):
        return jsonify(error="Dados inválidos."),400
    with lock:
        camera = camera_for(camera_id)
        if not camera:
            return jsonify(error="Câmera inexistente"),404
        if body.get("channel") != camera.get("channel"):
            return jsonify(error="Canal alterado. Atualize o painel."),409
        changes = {}
        try:
            if "areas" in body:
                items = body["areas"]
                areas.validate_areas(items)
                if body.get("previous") != camera["areas"]:
                    return jsonify(error="Áreas alteradas em outra sessão. Atualize o painel."),409
                changes["areas"] = items
                for kind,key in (("person","zone"),("vehicle","vehicle_zone")):
                    changes[key] = next((a["zone"] for a in items if a["kind"] == kind),
                                        None if kind=="vehicle" else [0,0,1,1])
            if "group" in body:
                if not isinstance(body["group"],str) or len(body["group"]) > 48:
                    raise ValueError
                changes["group"] = body["group"].strip()
            if "pause" in body:
                areas.validate_pause(body["pause"])
                changes["pause"] = body["pause"]
            if not changes:
                raise ValueError
        except (ValueError,TypeError):
            return jsonify(error="Confira nomes únicos, polígonos sem cruzamentos e horários distintos."),400
        previous = camera.copy()
        camera.update(changes)
        try:
            save()
        except OSError:
            camera.clear()
            camera.update(previous)
            return jsonify(error="Não foi possível salvar."),500
        if camera_id in workers:
            workers[camera_id].camera.update(changes)
        return jsonify(ok=True)


def channel_areas(camera, channel):
    saved = camera.setdefault("channel_zones", {})
    saved[str(camera["channel"])] = {k:camera[k] for k in ("zone","vehicle_zone","areas","pause")}
    result = saved.get(str(channel), [[0,0,1,1],None])
    if isinstance(result,list):
        return dict(zone=result[0],vehicle_zone=result[1],areas=areas.legacy(*result),pause=None)
    return result


@app.post("/api/cameras/<int:camera_id>/channel")
def switch_channel(camera_id):
    body = request.get_json()
    channel = body.get("channel") if isinstance(body, dict) else None
    if type(channel) is not int or not 1 <= channel <= 128:
        return jsonify(error="Canal inválido"), 400
    with lock:
        camera = camera_for(camera_id)
        if not camera or camera["type"] != "intelbras":
            return jsonify(error="Selecione um DVR Intelbras configurado."), 400
        previous = camera["channel"]
        if previous != channel:
            camera.update(channel_areas(camera, channel))
            camera["channel"] = channel
            try:
                save()
            except OSError:
                camera["channel"] = previous
                camera.update(camera["channel_zones"][str(previous)])
                return jsonify(error="Falha ao salvar o canal."), 500
            if camera_id in workers:
                stop_camera(camera_id, persist=False)
                start_camera(camera_id, persist=False)
        return jsonify(channel=channel)


@app.post("/api/cameras/<int:camera_id>/<action>")
def control(camera_id, action):
    if camera_for(camera_id) is None or action not in ("start", "stop"):
        return jsonify(error="Ação inválida"), 400
    with lock:
        if action == "start" and camera_for(camera_id)["type"] == "browser":
            stop_camera(camera_id, persist=False)
        (start_camera if action == "start" else stop_camera)(camera_id)
        worker = workers.get(camera_id)
        return jsonify(ok=True, token=worker.token if worker and action == "start" else None)


@app.post("/api/browser/<int:camera_id>/frame")
def browser_frame(camera_id):
    body = request.get_json()
    with lock:
        worker = workers.get(camera_id)
        token = str(body.get("token", ""))
        if not worker or not worker.token or not compare_digest(worker.token, token):
            return jsonify(error="Sessão de câmera inválida"), 403
    import base64
    try:
        raw = base64.b64decode(body.get("image", ""), validate=True)
        image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.shape[0] > 1080 or image.shape[1] > 1920:
            raise ValueError()
    except (ValueError, TypeError, cv2.error):
        return jsonify(error="Imagem inválida"), 400
    try:
        worker.frames.put_nowait(image)
    except queue.Full:
        try:
            worker.frames.get_nowait()
        except queue.Empty:
            pass
        try:
            worker.frames.put_nowait(image)
        except queue.Full:
            pass
    return jsonify(ok=True)


@app.post("/api/browser/<int:camera_id>/close")
def browser_close(camera_id):
    body = request.get_json()
    with lock:
        worker = workers.get(camera_id)
        if not worker or not worker.token or not compare_digest(worker.token, str(body.get("token", ""))):
            return jsonify(error="Sessão de câmera inválida"), 403
        stop_camera(camera_id)
    return jsonify(ok=True)


@app.post("/api/discover")
def discover():
    message = '''<?xml version="1.0" encoding="utf-8"?>
    <e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"
     xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing"
     xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
     xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
    <e:Header><w:MessageID>uuid:MESSAGE_ID</w:MessageID>
    <w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>
    <w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>
    <e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body>
    </e:Envelope>'''
    import uuid
    found = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
            sock.settimeout(0.3)
            sock.sendto(message.replace("MESSAGE_ID", str(uuid.uuid4())).encode(),
                        ("239.255.255.250", 3702))
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                try:
                    packet, address = sock.recvfrom(65535)
                    root = ElementTree.fromstring(packet)
                    if any(node.tag.endswith("}XAddrs") for node in root.iter()):
                        found.add(address[0])
                except socket.timeout:
                    continue
                except ElementTree.ParseError:
                    continue
    except OSError:
        return jsonify(error="Não foi possível pesquisar nesta rede"), 503
    return jsonify(addresses=sorted(found))


@app.get("/audio/<int:camera_id>")
def listen(camera_id):
    token = g.token
    with lock:
        worker = workers.get(camera_id)
        if not worker or worker.camera["type"] not in ("rtsp","intelbras") or not worker.frame:
            return jsonify(error="Áudio indisponível."),404
        camera = worker.camera.copy()

    def active():
        return not worker.stop_event.is_set() and bool(accounts.lookup(token))

    response = Response(audio_packets(camera,active),mimetype="audio/mpeg")
    response.headers["X-Accel-Buffering"] = "no"
    return response


@app.get("/stream/<int:camera_id>")
def stream(camera_id):
    token = g.token
    with lock:
        worker = workers.get(camera_id)
    if not worker:
        return Response(status=404)
    def frames():
        last = None
        while accounts.lookup(token):
            with worker.frame_ready:
                worker.stream_until = time.monotonic()+3
                worker.frame_ready.wait_for(lambda: worker.stop_event.is_set() or
                                            (worker.frame and worker.frame is not last),timeout=1)
                if worker.stop_event.is_set():
                    return
                frame = worker.frame
            if frame and frame is not last:
                last = frame
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n")
    return Response(frames(), mimetype="multipart/x-mixed-replace; boundary=frame",
                    headers={"X-Accel-Buffering":"no"})


if __name__ == "__main__":
    host = "127.0.0.1"
    restore_cameras()
    app.run(host=host, port=int(os.getenv("PORT", "8766")), threaded=True, use_reloader=False)
