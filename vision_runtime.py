"""Load MediaPipe vision without probing a local microphone on headless hosts."""
import sys

# MediaPipe imports its optional AudioRecord module even for vision tasks.
# On headless Linux, PortAudio can raise an uncaught initialization error.
# Use MediaPipe's supported missing-device path only during its initial import.
skip_device = sys.platform.startswith("linux") and "sounddevice" not in sys.modules
if skip_device:
    sys.modules["sounddevice"] = None
try:
    import mediapipe as mp
finally:
    if skip_device:
        sys.modules.pop("sounddevice", None)
