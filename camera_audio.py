"""Live RTSP audio for the selected camera. No microphone capture or recordings."""
from urllib.parse import quote

import av


def rtsp_url(camera):
    auth = ""
    if camera["username"]:
        auth = quote(camera["username"],safe="")+":"+quote(camera["password"],safe="")+"@"
    if camera["type"]=="intelbras":
        path = f'cam/realmonitor?channel={camera.get("channel",1)}&subtype={camera.get("subtype",0)}'
    else:
        path = camera["stream"]
    return f'rtsp://{auth}{camera["host"]}:{camera["port"]}/{path}'


def encode(frames):
    encoder = av.CodecContext.create("libmp3lame","w")
    encoder.sample_rate = 24000
    encoder.layout = "mono"
    encoder.format = "fltp"
    encoder.bit_rate = 64000
    encoder.open()
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=24000,
                                  frame_size=encoder.frame_size)
    for frame in frames:
        frame.pts = None
        for converted in resampler.resample(frame):
            for packet in encoder.encode(converted):
                yield bytes(packet)


def audio_packets(camera, active):
    try:
        options = {"rtsp_transport":"tcp"}
        if camera["type"]!="intelbras":
            options["allowed_media_types"]="audio"
        with av.open(rtsp_url(camera),format="rtsp",timeout=(5,5),options=options) as source:
            if not source.streams.audio:
                return
            for packet in encode(source.decode(audio=0)):
                if not active():
                    return
                yield packet
    except (av.FFmpegError, OSError, ValueError, RuntimeError):
        # Never log an exception whose message may contain the authenticated URL.
        return
