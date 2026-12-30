import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import access
import camera_store
import app as server


class AccessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        key = patch.object(camera_store,"key_path",return_value=Path(self.tmp.name)/"test.key")
        key.start()
        self.addCleanup(key.stop)
        self.client = server.app.test_client()
        self.origin = {"Origin":"http://localhost"}
        self.credentials = {"name":"owner", "password":secrets.token_urlsafe(24)}
        # Isolate credentials, camera settings and writes from any real installation.
        accounts = server.accounts
        for obj, name, value in [
            (accounts,"path",access.Accounts(Path(self.tmp.name)).path),
            (accounts,"sessions",{}),(accounts,"attempts",access.deque()),
            (server,"archive",server.captures.Archive(Path(self.tmp.name))),
            (server,"event_file",Path(self.tmp.name)/"events.json"),
            (server,"alerts",server.Alerts(Path(self.tmp.name))),
            (server,"whatsapp",server.WhatsApp(Path(self.tmp.name))),
            (server,"cameras",server.defaults()),(server,"workers",{}),(server,"events",[]),
            (server,"config_file",Path(self.tmp.name)/"cameras.json")]:
            ctx = patch.object(obj,name,value)
            ctx.start()
            self.addCleanup(ctx.stop)
        for camera in server.cameras:
            camera.update(server.monitor.settings(camera))

    def sign_in(self):
        result = self.client.post("/login", data=dict(self.credentials,confirm=self.credentials["password"]),
                                  headers=self.origin)
        self.assertEqual(result.status_code,302)
        self.assertIn("HttpOnly",result.headers["Set-Cookie"])
        self.assertEqual(self.client.get("/").status_code,200)
        return self.headers(self.client)

    def headers(self,client):
        cookie = client.get_cookie(access.COOKIE)
        return {**self.origin,"X-CSRF-Token":server.accounts.lookup(cookie.value)[3]}

    def test_alert_frames(self):
        self.sign_in()
        camera=server.cameras[1]
        camera.update(type="rtsp",mode="area")
        server.alerts.config=[dict(id="home",name="Home",enabled=True,ids=[2],photos=True,
                                   all_events=True,token="mock",chat="-5")]
        server.whatsapp.config=[]
        with patch("telegram.threading.Thread"),patch("telegram.api") as api:
            for jpeg in (b"first-frame",b"second-frame"):
                server.record_event(camera,"Pessoa na área",True,jpeg,False,"person")
            server.alerts.run()
            self.assertEqual(api.call_count,2)
        history=self.client.get("/api/status?camera=2").json["events"]
        self.assertEqual(len(history),2)
        for event,jpeg in zip(history,(b"second-frame",b"first-frame")):
            self.assertTrue(event["photo_ready"] and event["delivery"])
            url="/api/captures/"+event["capture"]
            self.assertEqual(self.client.get(url).data,jpeg)
            self.assertNotIn(jpeg,(Path(self.tmp.name)/"captures"/(event["capture"]+".enc")).read_bytes())
        server.events[1]["expires"]=0
        self.assertEqual(self.client.get(url).status_code,404)

    def test_performance(self):
        self.sign_in()
        with patch("app.fall_ai.model_status",return_value="ok"):
            data=self.client.get("/api/performance").json
        self.assertEqual(len(data["cameras"]),len(server.cameras))
        self.assertIn("cpu",data)

    def test_no_public_data(self):
        self.assertEqual(self.client.get("/audio/1").status_code,401)
        for path in ("/api/status","/api/vehicles","/api/users","/stream/1","/api/usb-cameras"):
            self.assertEqual(self.client.get(path).status_code,401)
        self.assertEqual(self.client.get("/").status_code,302)
        self.assertEqual(self.client.get("/login",headers={"X-Forwarded-For":"192.0.2.1"}).status_code,403)
        self.assertEqual(self.client.post("/login",data=self.credentials).status_code,403)
        self.assertEqual(self.client.get("/login",base_url="http://invalid.example").status_code,400)

    def test_camera_and_csrf(self):
        headers = self.sign_in()
        camera = server.cameras[0]
        camera.update(type="intelbras",host="dvr.invalid",channel=2,subtype=0,password=secrets.token_hex(12))
        data = {"name":"Nova","source":1,"channel":7}
        self.assertEqual(self.client.post("/api/cameras",headers=self.origin,json=data).status_code,403)
        result = self.client.post("/api/cameras",headers=headers,json=data)
        self.assertEqual(result.status_code,201)
        self.assertEqual(server.camera_for(result.json["id"])["password"],camera["password"])
        response = self.client.get("/api/status")
        self.assertNotIn(camera["password"],response.get_data(as_text=True))
        self.assertNotIn(camera["password"],server.config_file.read_text(encoding="utf-8"))
        self.assertEqual(camera_store.load(server.config_file)[0][-1]["password"],camera["password"])
        self.assertEqual(response.json["cameras"][-1]["channel"],7)
        self.assertFalse(response.json["cameras"][-1]["running"])
        self.assertEqual(self.client.post("/logout",headers=headers,json={}).status_code,200)
        self.assertEqual(self.client.get("/api/status").status_code,401)

    def test_viewer_permissions_and_revocation(self):
        headers = self.sign_in()
        viewer = {"name":"viewer","password":secrets.token_urlsafe(24)}
        self.assertEqual(self.client.post("/api/users",headers=headers,json=viewer).status_code,200)
        client = server.app.test_client()
        self.assertEqual(client.post("/login",data=viewer,headers=self.origin).status_code,302)
        response = client.get("/api/status")
        self.assertEqual(response.status_code,200)
        self.assertNotIn("host",response.json["cameras"][0])
        self.assertEqual(client.get("/api/performance").status_code,403)
        self.assertEqual(client.get("/api/captures/foo").status_code,403)
        self.assertEqual(client.get("/api/users").status_code,403)
        self.assertEqual(self.client.get("/api/users").json["users"],
                         [{"name":"owner","admin":True},{"name":"viewer","admin":False}])
        self.assertEqual(client.post("/api/suggestions",headers=self.headers(client),json={"token":""}).status_code,403)
        self.assertEqual(client.get("/api/whatsapp").status_code,403)
        self.assertEqual(client.get("/api/whatsapp/qr").status_code,403)
        self.assertEqual(client.get("/api/telegram").status_code,403)
        self.assertEqual(client.get("/api/updates").status_code,403)
        self.assertEqual(client.post("/api/updates",json={},headers=self.headers(client)).status_code,403)
        for path in ("/api/cameras","/api/users","/api/discover","/api/cameras/1/stop","/api/cameras/1/zone",
                     "/api/groups","/api/telegram","/api/whatsapp","/api/backup","/api/cameras/1/delete"):
            self.assertEqual(client.post(path,headers=self.headers(client),json={}).status_code,403)
        self.client.post("/api/users",headers=headers,json={"name":"viewer","remove":True})
        self.assertEqual(client.get("/api/status").status_code,401)

    def test_roles(self):
        headers=self.sign_in()
        def manage(**body):
            return self.client.post("/api/users",json=body,headers=headers)
        pw=secrets.token_hex(12)
        self.assertEqual(manage(name="second",password=pw,admin=True).status_code,200)
        token=server.accounts.login("second",pw)
        self.assertTrue(server.accounts.lookup(token)[1])
        self.assertEqual(manage(name="owner",admin=False,change_role=True).status_code,400)
        self.assertEqual(manage(name="second",admin=False,change_role=True).status_code,200)
        self.assertIsNone(server.accounts.lookup(token))
        self.assertFalse(server.accounts.lookup(server.accounts.login("second",pw))[1])
        self.assertEqual(manage(name="second",admin=True,change_role=True).status_code,200)
        with self.assertRaises(ValueError):
            server.accounts.create("other",pw,True)

    def test_password_minimum(self):
        for admin in (True, False):
            name = "owner" if admin else "viewer"
            password = secrets.token_hex(4)
            with self.assertRaises(ValueError):
                server.accounts.create(name,password[:7],admin)
            server.accounts.create(name,password,admin)
            self.assertTrue(server.accounts.login(name,password))

    def test_named_areas_and_pause_per_channel(self):
        headers = self.sign_in()
        camera = server.cameras[0]
        camera.update(type="intelbras",channel=3,enabled=False)
        path = "/api/cameras/1/"
        rules = camera["areas"] + [dict(kind="pool",name="Piscina",zone=[.1,.2,.5,.9])]
        pause = dict(day=4,start="04:00",end="17:00",name="Feira")
        data = dict(group="Teste",areas=rules,previous=camera["areas"],pause=pause,channel=3)
        self.assertEqual(self.client.post(path+"organization",headers=headers,json=data).status_code,200)
        self.assertEqual(self.client.post(path+"organization",headers=headers,json=data).status_code,409)
        self.client.post(path+"channel",headers=headers,json={"channel":4})
        self.assertEqual(len(camera["areas"]),1)
        self.assertIsNone(camera["pause"])
        self.client.post(path+"channel",headers=headers,json={"channel":3})
        stored = camera_store.load(server.config_file)[0][0]
        self.assertEqual(stored["areas"],rules)
        self.assertEqual(stored["pause"],pause)
        self.assertEqual(stored["group"],"Teste")

    def test_groups_and_delete(self):
        headers=self.sign_in()
        for camera in server.cameras[:2]:
            camera["group"]="Casa"
        with patch.object(server,"record_event"):
            for old,new in [("Casa","Local"),("Local","")]:
                result=self.client.post("/api/groups",headers=headers,json=dict(group=old,name=new))
                self.assertEqual(result.status_code,200)
                self.assertTrue(all(c["group"]==new for c in server.cameras[:2]))
            for camera in list(server.cameras):
                result=self.client.post(f"/api/cameras/{camera['id']}/delete",headers=headers,json={"name":camera["name"]})
                self.assertEqual(result.status_code,200)
            self.assertEqual(server.cameras,[])
            self.assertEqual(self.client.post("/api/cameras",headers=headers,json={"name":"Nova"}).status_code,201)

    def test_bulk_group(self):
        headers=self.sign_in()
        def update(**body):
            return self.client.post("/api/groups",headers=headers,json=body).status_code
        self.assertEqual(update(group="",name="Casa",ids=[1,3]),200)
        self.assertEqual(update(group="",name="Rua",ids=[2]),200)
        self.assertEqual(update(group="Casa",name="Casa",ids=[1],previous=[]),409)
        self.assertEqual(update(group="Casa",name="Local",ids=[2,3]),200)
        self.assertEqual([c.get("group","") for c in server.cameras],["","Local","Local",""])

    def test_suggestions(self):
        headers=self.sign_in()
        settings=server.suggestions
        token="github_pat_"+secrets.token_hex(25)
        with patch.object(settings,"path",Path(self.tmp.name)/"issues.enc"), patch.object(settings,"last",{}), patch("suggestions.publish",return_value=42) as publish:
            def call(**body):
                return self.client.post("/api/suggestions",headers=headers,json=body)
            self.assertTrue(call(token=token).json["ready"])
            self.assertNotIn(token.encode(),settings.path.read_bytes())
            body=dict(kind="Erro",title="Teste",message="Descrição de teste")
            self.assertEqual(call(**body).status_code,400)
            publish.assert_not_called()
            self.assertEqual(call(**body,confirmed=True).json["number"],42)
            self.assertEqual(call(**body,confirmed=True).status_code,429)
            publish.assert_called_once_with(token,"Erro","Teste","Descrição de teste")

    def test_backup_roundtrip(self):
        headers = self.sign_in()
        def call(**body):
            return self.client.post("/api/backup",headers=headers,json=body)
        with patch.object(server,"alerts",server.Alerts(Path(self.tmp.name))) as alerts, patch.object(server,"restore_cameras"):
            alerts.store([dict(id="one",enabled=True,token="sample-secret")])
            server.cameras[0].update(group="Group",password="sample-password")
            archive = call(action="export").json["backup"]
            self.assertNotIn("sample-password",archive)
            self.assertNotIn("sample-secret",archive)
            server.cameras[0]["group"]="Changed"
            self.assertEqual(call(action="restore",backup=archive[:-10]).status_code,400)
            self.assertEqual(server.cameras[0]["group"],"Changed")
            self.assertEqual(call(action="restore",backup=archive).status_code,200)
            self.assertEqual(server.cameras[0]["group"],"Group")
            self.assertFalse(alerts.load()[0]["enabled"])
            self.assertEqual(camera_store.load(server.config_file)[0][0]["password"],"sample-password")

    def test_telegram(self):
        headers=self.sign_in()
        alerts=server.Alerts(Path(self.tmp.name))
        token="123:"+secrets.token_hex(20)
        def submit(action,**data):
            return self.client.post("/api/telegram",headers=headers,json=dict(action=action,**data))
        with patch.object(server,"alerts",alerts), patch("telegram.api") as api, patch.dict("os.environ",TELEGRAM_ENABLED="0"):
            code=self.client.get("/api/telegram").json["code"]
            api.return_value=[dict(message=dict(text="/vincular@DemoBot "+code,chat=dict(id=123)))]
            self.assertEqual(submit("find",token=token,code=code).json["chat"],"123")
            self.assertEqual(submit("find",token=token,code=code).status_code,400)
            self.assertEqual(submit("save",token=token,chat="123",enabled=True,name="Casa",ids=[]).status_code,400)
            code=self.client.get("/api/telegram").json["code"]
            api.return_value=[dict(channel_post=dict(text=code,chat=dict(id=-100123,type="channel")))]
            self.assertEqual(submit("find",token=token,code=code,kind="group").status_code,400)
            self.assertEqual(submit("find",token=token,code=code,kind="channel").json["chat"],"-100123")
            saved=submit("save",token=token,chat="123",enabled=True,name="Casa",ids=[1,3])
            self.assertEqual(saved.status_code,200)
            rid=saved.json["selected"]
            other=submit("save",reuse=rid,chat="-245",enabled=True,name="Outro",ids=[2,3])
            self.assertEqual(other.status_code,200)
            self.assertNotIn(token.encode(),alerts.path.read_bytes())
            alerts.config=None
            self.assertNotIn(token.encode(),self.client.get("/api/telegram").data)
            self.assertEqual(submit("test",id=rid,chat="123").status_code,200)
            api.assert_called_with(token,"sendMessage",chat_id="123",text="GLB Solutions · Teste de alertas")
            event=dict(simulation=True,alarm=True,id=1,message="Alerta",camera="Rua",time="12h")
            with patch("telegram.threading.Thread") as worker:
                alerts.dispatch(event)
                alerts.dispatch(dict(event,simulation=False,alarm=False))
                worker.assert_not_called()
                for _ in range(2):
                    alerts.dispatch(dict(event,simulation=False))
                worker.return_value.start.assert_called_once()
                self.assertEqual([job[2]["chat"] for job in alerts.pending],["123"])
                alerts.run()
                for cid,chats in [(2,["-245"]),(3,["123","-245"])]:
                    alerts.dispatch(dict(event,simulation=False,id=cid))
                    self.assertEqual([job[2]["chat"] for job in sorted(alerts.pending)],chats)
                    alerts.run()
                worker.reset_mock()
                alerts.dispatch(dict(event,simulation=False,id=4))
                worker.assert_not_called()
            self.assertEqual(len(submit("delete",id=rid).json["routes"]),1)
            self.assertEqual(alerts.reserved_ids(),[2,3])

    def test_telegram_snapshot(self):
        import time
        headers=self.sign_in()
        def send():
            return self.client.post("/api/telegram",headers=headers,json=dict(
                action="test_photo",token="123:"+secrets.token_hex(20),chat="-12",ids=[2],camera=2,photos=True))
        with patch.object(server,"alerts",server.Alerts(Path(self.tmp.name))),patch("telegram.api") as api:
            self.assertEqual(send().status_code,400)
            worker=server.CameraWorker(server.cameras[1])
            server.workers[2]=worker
            worker.frame=b"current-frame"
            self.assertEqual(send().status_code,400)
            api.assert_not_called()
            worker.last_frame=time.monotonic()
            self.assertEqual(send().status_code,200)
            self.assertEqual(api.call_args.kwargs["photo"],worker.frame)
            self.assertEqual(api.call_args.args[1],"sendPhoto")

    def test_telegram_legacy(self):
        import json
        alerts=server.Alerts(Path(self.tmp.name))
        old=dict(enabled=True,token="123:"+secrets.token_hex(20),chat="-123",all_events=True)
        alerts.path.write_bytes(camera_store.cipher(create=True).encrypt(json.dumps(old).encode()))
        route=alerts.setup()["routes"][0]
        self.assertTrue(route["enabled"])
        self.assertIsNone(route["ids"])
        self.assertNotIn("token",route)
        updated=alerts.setup(dict(action="save",id=route["id"],name="Casa",chat="-123",ids=[3],enabled=True),[3])
        self.assertEqual(updated["routes"][0]["ids"],[3])

    def test_selected_camera_history(self):
        self.sign_in()
        camera=server.cameras[0]
        camera.update(type="intelbras",channel=5)
        server.events.extend([dict(id=1,channel=5,message="Aqui"),dict(id=1,channel=4,message="Outro canal"),
                              dict(id=2,channel=5,message="Outra câmera")])
        result=self.client.get("/api/status?camera=1").json
        self.assertEqual([e["message"] for e in result["events"]],["Aqui"])
        self.assertNotIn("trace",result["cameras"][0])
        self.assertNotIn("fall_trace",server.app.view_functions)
        registry=server.Registry(Path(self.tmp.name))
        with patch.object(server,"registry",registry):
            registry.add(camera,"Carro","Passagem")
            for _ in range(33):
                registry.add(dict(camera,id=2),"Carro","Passagem")
            registry.add(dict(camera,channel=4),"Moto","Passagem")
            result=self.client.get("/api/vehicles?camera=1").json
            self.assertEqual(len(result["entries"]),1)
            self.assertEqual(result["entries"][0]["channel"],5)
            self.assertFalse(result["more"])
            self.assertEqual(self.client.get("/api/vehicles").status_code,404)

    def test_listen_only_on_live_network_camera(self):
        self.sign_in()
        worker=server.CameraWorker(server.cameras[0])
        server.workers[1]=worker
        worker.frame=b"test"
        self.assertEqual(self.client.get("/audio/1").status_code,404)
        worker.camera.update(type="rtsp")
        with patch.object(server,"audio_packets",return_value=iter([b"sound"])) as packets:
            response=self.client.get("/audio/1")
            self.assertEqual(response.data,b"sound")
            self.assertEqual(response.mimetype,"audio/mpeg")
            active=packets.call_args.args[1]
            self.assertTrue(active())
            worker.stop_event.set()
            self.assertFalse(active())

    def test_limit(self):
        for _ in range(6):
            self.client.post("/login",data={},headers=self.origin)
        self.assertEqual(self.client.post("/login",data={},headers=self.origin).status_code,429)

    def test_lan_setup_requires_tls_and_installation_code(self):
        from flask import Flask
        folder = Path(self.tmp.name)/"lan"
        app = Flask(__name__,template_folder=str(Path(server.__file__).parent/"templates"))
        with patch.dict(access.os.environ, MONITOR_LAN="192.168.10.20"):
            accounts = access.install(app,folder)
        client = app.test_client()
        base = "https://192.168.10.20:8766"
        remote = {"REMOTE_ADDR":"192.168.10.30"}
        opts = dict(base_url=base,environ_overrides=remote,headers={"Origin":base})
        self.assertEqual(client.get("/login",base_url="http://192.168.10.20:8766",environ_overrides=remote).status_code,403)
        self.assertEqual(client.get("/login",base_url=base,environ_overrides={"REMOTE_ADDR":"203.0.113.4"}).status_code,403)
        self.assertEqual(client.get("/login",**opts).status_code,200)
        code=secrets.token_hex(8)
        (folder/"setup-code").write_text(code)
        data=dict(self.credentials,confirm=self.credentials["password"])
        self.assertEqual(client.post("/login",data=data,**opts).status_code,400)
        self.assertFalse(accounts.initialized())
        result=client.post("/login",data=dict(data,code=code),**opts)
        self.assertEqual(result.status_code,302)
        self.assertIn("Secure",result.headers["Set-Cookie"])
        self.assertFalse((folder/"setup-code").exists())
        self.assertTrue(accounts.initialized())

    def test_auto_release_after_cached_check(self):
        import updates
        self.sign_in()
        with patch.object(updates,"CACHE",None), patch.object(updates,"latest",return_value=updates.VERSION) as latest:
            self.assertFalse(self.client.get("/api/updates").json["available"])
            latest.return_value="99.0.1"
            self.assertFalse(self.client.get("/api/updates").json["available"])
            updates.CACHE=(updates.CACHE[0]-120,updates.VERSION)
            self.assertTrue(self.client.get("/api/updates").json["available"])
            self.assertEqual(latest.call_count,2)

    def test_release_check_and_update(self):
        import updates
        headers=self.sign_in()
        marker=Path(self.tmp.name)/"update-request"
        with patch.dict(access.os.environ,GLB_MANAGED="1",MONITOR_DATA=self.tmp.name), \
             patch.object(updates,"CACHE",None),patch.object(updates,"github") as github:
            github.return_value=dict(tag_name="v99.1.2",draft=False,prerelease=False)
            self.assertTrue(self.client.get("/api/updates").json["available"])
            def apply(ver):
                return self.client.post("/api/updates",json={"version":ver},headers=headers)
            self.assertEqual(apply("../../invalid").status_code,409)
            github.return_value["prerelease"]=True
            self.assertEqual(apply("99.1.2").status_code,503)
            self.assertFalse(marker.exists())
            github.return_value["prerelease"]=False
            self.assertTrue(apply("99.1.2").json["busy"])
            self.assertEqual(marker.read_text(),"99.1.2")
            self.assertTrue(self.client.get("/api/updates?status=1").json["busy"])

    def test_external_requires_proxy_and_prior_setup(self):
        from flask import Flask
        app = Flask(__name__,template_folder=str(Path(server.__file__).parent/"templates"))
        with patch.dict(access.os.environ, MONITOR_DOMAIN="panel.example.org"):
            accounts = access.install(app,Path(self.tmp.name)/"external")
        client = app.test_client()
        url = "https://panel.example.org"
        headers = {"Origin":url,"X-Forwarded-Proto":"https","X-Forwarded-For":"192.0.2.42"}
        self.assertEqual(client.get("/login",base_url=url,headers=headers).status_code,403)
        accounts.create("owner",self.credentials["password"],True)
        self.assertEqual(client.get("/login",base_url=url).status_code,403)
        response = client.post("/login",base_url=url,headers=headers,data=self.credentials)
        self.assertEqual(response.status_code,302)
        self.assertIn("Secure",response.headers["Set-Cookie"])
