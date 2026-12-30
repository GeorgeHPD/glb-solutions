import os
import struct
import sys
from pathlib import Path


def list_usb_cameras():
    if sys.platform == "win32":
        import comtypes
        from pygrabber.dshow_graph import FilterGraph

        comtypes.CoInitialize()
        try:
            graph = FilterGraph()
            names = graph.get_input_devices()
            del graph
            return [{"id": f"dshow:{index}", "name": name} for index, name in enumerate(names)
                    if "virtual" not in name.lower()]
        finally:
            comtypes.CoUninitialize()

    if sys.platform.startswith("linux"):
        import fcntl

        devices = []
        aliases = {}
        for alias in sorted(Path("/dev/v4l/by-id").glob("*")):
            aliases.setdefault(str(alias.resolve()), str(alias))
        for path in sorted(Path("/dev").glob("video*")):
            try:
                descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                try:
                    capabilities = bytearray(104)
                    fcntl.ioctl(descriptor, 0x80685600, capabilities, True)
                finally:
                    os.close(descriptor)
                flags, device_flags = struct.unpack_from("II", capabilities, 84)
                flags = device_flags if flags & 0x80000000 else flags
                if not flags & (0x00000001 | 0x00001000):
                    continue
                driver = capabilities[:16].split(b"\0", 1)[0].decode(errors="replace")
                if "loopback" in driver.lower():
                    continue
                name = capabilities[16:48].split(b"\0", 1)[0].decode(errors="replace")
                device = aliases.get(str(path), str(path))
                devices.append({"id": device, "name": f"{name} ({path.name})"})
            except OSError:
                continue
        return devices
    return []


def open_usb_camera(cv2, camera):
    selected = camera.get("usb_id")
    if not selected:
        return cv2.VideoCapture(int(camera.get("device", 0)))
    devices = list_usb_cameras()
    device = next((item for item in devices if item["id"] == selected), None)
    if not device or device["name"] != camera.get("usb_name"):
        raise RuntimeError("Câmera USB desconectada")
    if sys.platform == "win32":
        return cv2.VideoCapture(int(selected.split(":")[1]), cv2.CAP_DSHOW)
    return cv2.VideoCapture(selected, cv2.CAP_V4L2)
