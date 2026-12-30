import os

bind = ["127.0.0.1:8766"]
if os.getenv("MONITOR_LAN"):
    bind.append(os.environ["MONITOR_LAN"]+":8766")
    certfile = os.path.join(os.environ["MONITOR_DATA"],"server.pem")
    keyfile = os.path.join(os.environ["MONITOR_DATA"],"server.key")
graceful_timeout = 8
workers = 1
threads = 8
timeout = 0


def post_worker_init(worker):
    from app import restore_cameras
    restore_cameras()
