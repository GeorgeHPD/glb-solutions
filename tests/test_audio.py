import io
import unittest

import av

from camera_audio import encode


class AudioTest(unittest.TestCase):
    def test_mono_resampling(self):
        def silence():
            for _ in range(20):
                frame=av.AudioFrame(format="s16",layout="mono",samples=800)
                frame.sample_rate=8000
                frame.planes[0].update(bytes(frame.planes[0].buffer_size))
                yield frame
        data=b"".join(encode(silence()))
        with av.open(io.BytesIO(data),format="mp3") as audio:
            self.assertEqual(audio.streams.audio[0].rate,24000)
            self.assertGreater(sum(frame.samples for frame in audio.decode(audio=0)),40000)
