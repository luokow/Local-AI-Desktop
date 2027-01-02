"""Offline media checks for the two editing orders. No desktop, server or playback."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
import wave

import av
import numpy as np
from PIL import Image

def load(name):
    path = Path(__file__).resolve().parents[1] / 'src' / 'QwenLocalChat.Core' / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

clip, studio = map(load, ('VideoClipWorker', 'VideoStudioWorker'))

def packets(path, kind):
    with av.open(str(path)) as movie:
        stream = getattr(movie.streams, kind)[0]
        return [(p.pts*p.time_base, p.dts*p.time_base, hashlib.sha256(bytes(p)).digest())
                for p in movie.demux(stream) if p.size]

def tone(path, hz, length):
    with wave.open(str(path), 'wb') as out:
        out.setparams((1, 2, 48000, 0, 'NONE', ''))
        samples = np.sin(np.arange(round(length * 48000)) * (2*np.pi*hz / 48000))
        out.writeframes((samples*3000).astype('<i2').tobytes())

def take(path, seconds, hz=331, tracks=1):
    with av.open(str(path), 'w') as out:
        v = out.add_stream('libx264', rate=24, options={'crf':'12', 'threads':'1'})
        v.width, v.height, v.pix_fmt = 160, 96, 'yuv420p'
        audio = [out.add_stream('aac', rate=48000) for _ in range(tracks)]
        for a in audio:
            a.layout = 'mono'
        for i in range(24*seconds):
            rgb = np.full((96,160,3), (36,62,115), dtype=np.uint8)
            rgb[15:80,64:74] = (200,35,37)
            rgb[71:79,i%145:i%145+10] = (201,187,50)
            frame = av.VideoFrame.from_ndarray(rgb, format='rgb24')
            frame.pts = i
            out.mux(v.encode(frame))
        out.mux(v.encode())
        for i,a in enumerate(audio):
            samples = .09*np.sin(np.arange(48000*seconds) * (2*np.pi*(hz+200*i) / 48000))
            frame = av.AudioFrame.from_ndarray(samples[None].astype('float32'), format='fltp', layout='mono')
            frame.sample_rate, frame.pts = 48000, 0
            out.mux(a.encode(frame))
            out.mux(a.encode())

def mix(source, target, wav):
    request = dict(operation='export', destination=str(target), sources=[dict(path=str(source), seconds=3)],
                   finish=dict(strictSourceLevel=True, keepLevel=True, voiceEngine='minimax-h3-recording'),
                   voices=[dict(path=str(wav), start=0, end=3)], subtitles=[])
    return studio.main(request)

def sign(source, target, logo, left, audio=None):
    spec = dict(logoPath=str(logo), logoSha256=hashlib.sha256(logo.read_bytes()).hexdigest(),
                start=0, end=2.5, keys=[dict(seconds=0, box=dict(x=left/160,y=.25,width=.375,height=.25),
                                             occlusion=dict(x=.4,y=.2,width=.0625,height=.6))])
    return clip.run(str(source), str(target), dict(sign=spec, signAudioPath=str(audio) if audio else None))

class EditOrder(unittest.TestCase):
    def test_mix_then_repaint_and_reverse(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original, logo, wav = root/'a.mp4', root/'mark.png', root/'b.wav'
            take(original,3)
            tone(wav,1231,.5)
            Image.new('RGB',(60,24),(28,218,43)).save(logo)
            before = [p.read_bytes() for p in (original, logo, wav)]
            marked, mixed = root/'left.mp4', root/'mixed.mp4'
            sign(original,marked,logo,20)
            mix(marked,mixed,wav)
            right = root/'right.mp4'
            sign(original,right,logo,92,mixed)
            voiced = root/'voiced.mp4'
            mix(original,voiced,wav)
            sign(voiced,root/'inverse-left.mp4',logo,20)
            inverse = root/'inverse-right.mp4'
            sign(voiced,inverse,logo,92)
            for item in (right,inverse):
                with av.open(str(item)) as movie:
                    frames = [f.to_ndarray(format='rgb24') for f in movie.decode(video=0)]
                self.assertEqual(len(frames),72)
                for n,f in enumerate(frames):
                    self.assertLess(f[36,32,1],100)
                    self.assertGreater(f[36,69,0],145)
                    self.assertEqual(bool(f[36,114,1]>160), n<60)
                self.assertEqual(packets(item,'audio'),packets(mixed,'audio'))
            self.assertEqual(packets(original,'audio'),packets(marked,'audio'))
            self.assertEqual(packets(marked,'video'),packets(mixed,'video'))
            self.assertEqual(packets(original,'video'),packets(voiced,'video'))
            self.assertEqual(before,[p.read_bytes() for p in (original,logo,wav)])
            short = root/'short.mp4'
            take(short,2)
            with self.assertRaisesRegex(ValueError,'sign-audio-sync'):
                sign(original,root/'wrong.mp4',logo,92,short)
            self.assertFalse((root/'wrong.mp4').exists())

    def test_ambiguous_audio_stops_before_export(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, logo, voice = root/'two-tracks.mp4', root/'logo.png', root/'voice.wav'
            take(source,3,tracks=2)
            Image.new('RGB',(60,24),'green').save(logo)
            tone(voice,1231,.5)
            with self.assertRaisesRegex(ValueError,'sign-streams'):
                sign(source,root/'sign.mp4',logo,20)
            with self.assertRaisesRegex(ValueError,'voice-mix-streams'):
                mix(source,root/'mix.mp4',voice)
            self.assertEqual(set(root.iterdir()),{source,logo,voice})

if __name__ == '__main__':
    unittest.main()
