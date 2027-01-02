"""Small offline fixtures for sign movement and protected occlusion; no playback."""
import hashlib
import importlib.util
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('worker', HERE/'src/QwenLocalChat.Core/VideoClipWorker.py')
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
studio_spec = importlib.util.spec_from_file_location('studio', HERE/'src/QwenLocalChat.Core/VideoStudioWorker.py')
studio = importlib.util.module_from_spec(studio_spec)
studio_spec.loader.exec_module(studio)


def source(path, color, offset=0, road=False, with_audio=True):
    with av.open(str(path), 'w') as out:
        video = out.add_stream('libx264', rate=8, options={'crf':'10','preset':'ultrafast'})
        video.width = video.height = 64
        video.pix_fmt = 'yuv420p'
        sound = out.add_stream('aac', rate=8000) if with_audio else None
        if sound: sound.layout = 'mono'
        for n in range(8):
            rgb = np.full((64,64,3),color,dtype=np.uint8)
            if road:
                rgb[:20] = (65,105,180)
                x=40-2*n
                rgb[8:24,x:x+16] = (20,45,145)
                if n >= 4: rgb[8:24,24:32] = (180,30,30)
            else:
                rgb[24:40,24:40] = (180,30,30)
            frame = av.VideoFrame.from_ndarray(rgb,format='rgb24')
            frame.pts, frame.time_base = n+offset*8,Fraction(1,8)
            out.mux(video.encode(frame))
        out.mux(video.encode())
        if sound:
            pcm = np.zeros((1,8000),dtype='float32'); pcm[0,2000:2400] = .2
            audio = av.AudioFrame.from_ndarray(pcm,format='fltp',layout='mono')
            audio.pts,audio.sample_rate,audio.time_base = offset*8000,8000,Fraction(1,8000)
            out.mux(sound.encode(audio)); out.mux(sound.encode())


def audio_hash(path):
    with av.open(str(path)) as f:
        return hashlib.sha256(b''.join(bytes(p) for p in f.demux(f.streams.audio[0]) if p.size)).hexdigest()


def first_audio_relative_to_video(path):
    with av.open(str(path)) as f:
        v=f.streams.video[0]; origin=(v.start_time or 0)*v.time_base
        return float(next(p for p in f.demux(f.streams.audio[0]) if p.size).pts*f.streams.audio[0].time_base-origin)


def pixels(path):
    with av.open(str(path)) as f:
        return [x.to_ndarray(format='rgb24') for x in f.decode(video=0)]


class ReviewSoundTest(unittest.TestCase):
    @staticmethod
    def pcm(signals, pts=0):
        data = np.full((1, 16000), 128, dtype=np.uint8)
        for sample, value in signals:
            data[0, 2*sample+1] = value
        block = av.AudioFrame.from_ndarray(data, format="u8", layout="stereo")
        block.pts, block.sample_rate, block.time_base = pts, 8000, Fraction(1,8000)
        return block

    def test_silence_and_right_channel_below_midpoint(self):
        self.assertEqual(studio.audio_levels([self.pcm([])], 0), (0, 0, 1, None))
        right = self.pcm([(1000,64), (3000,143)], 8000)
        self.assertEqual(studio.audio_levels([right], 1), (.5, 0, 1, .125))

    def test_untimed_louder_sound_has_no_previous_seek_point(self):
        weak = self.pcm([(64,160)])
        loud = self.pcm([(7999,224)], None)
        self.assertEqual(studio.audio_levels([weak, loud], 0), (.75, 0, 1, None))
        self.assertEqual(studio.audio_levels([loud, weak], 0), (.75, 0, 1, None))

    def test_signed_and_planar_audio_preserve_sample_time(self):
        for sample_format, dtype, value in [("fltp", np.float32, -.5), ("s16p", np.int16, -16384)]:
            data = np.zeros((2,8000), dtype=dtype)
            data[1,3000] = value
            frame = av.AudioFrame.from_ndarray(data, format=sample_format, layout="stereo")
            frame.pts, frame.sample_rate, frame.time_base = 800, 8000, Fraction(1,8000)
            peak, start, end, peak_at = studio.audio_levels([frame], 0)
            self.assertAlmostEqual(peak, .5, places=4)
            self.assertEqual((start, end, peak_at), (.1, 1.1, .475))


class SignTest(unittest.TestCase):
    def test_motion_occlusion_and_original_audio(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d); logo=d/'logo.png'; Image.new('RGBA',(8,8),(20,230,20,255)).save(logo)
            for i,color in enumerate((75,125)):
                original=d/f'source{i}.mp4'; output=d/f'out{i}.mp4'; source(original,color,offset=i*2)
                sign=dict(text=None,logoPath=str(logo),logoSha256=hashlib.sha256(logo.read_bytes()).hexdigest(),
                    start=.125,end=.875,backplate=True,keys=[
                        dict(seconds=.125,box=dict(x=.125,y=.375,width=.25,height=.25),occlusion=None),
                        dict(seconds=.75,box=dict(x=.5,y=.375,width=.25,height=.25),occlusion=dict(x=.375,y=.375,width=.125,height=.25))])
                info=worker.run(str(original),str(output),dict(sign=sign))
                self.assertTrue(info['hasAudio']); self.assertEqual(audio_hash(original),audio_hash(output))
                self.assertLess(abs(first_audio_relative_to_video(original)-first_audio_relative_to_video(output)),.001)
                frames=pixels(output); self.assertEqual(len(frames),8)
                originals=pixels(original)
                self.assertLess(np.mean(np.abs(frames[2][:8,:8].astype('int16')-originals[2][:8,:8].astype('int16'))),5)
                self.assertGreater(int(frames[2][30,20,1]),int(frames[2][30,20,0])+50)
                self.assertGreater(int(frames[6][30,38,1]),int(frames[6][30,38,0])+50)
                self.assertGreater(int(frames[6][30,26,0]),int(frames[6][30,26,1])+40)
                self.assertLess(abs(int(frames[0][5,5,0])-color),15)
            with self.assertRaises(IndexError): worker.sign_at([],0)

    def test_different_road_sign_moves_left_and_has_foreground(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d); original=d/'road.mp4'; output=d/'repaired.mp4'; logo=d/'arrow.png'
            Image.new('RGBA',(8,8),(10,240,10,255)).save(logo)
            source(original,45,road=True)
            sign=dict(text=None,logoPath=str(logo),logoSha256=hashlib.sha256(logo.read_bytes()).hexdigest(),
                start=.125,end=.875,backplate=True,keys=[
                    dict(seconds=.125,box=dict(x=38/64,y=8/64,width=.25,height=.25),occlusion=None),
                    dict(seconds=.75,box=dict(x=28/64,y=8/64,width=.25,height=.25),
                        occlusion=dict(x=24/64,y=8/64,width=8/64,height=.25))])
            worker.run(str(original),str(output),dict(sign=sign))
            frames=pixels(output)
            self.assertEqual(audio_hash(original),audio_hash(output))
            self.assertGreater(int(frames[2][15,42,1]),int(frames[2][15,42,0])+50)
            self.assertGreater(int(frames[6][15,36,1]),int(frames[6][15,36,0])+50)
            self.assertGreater(int(frames[6][15,28,0]),int(frames[6][15,28,1])+40)
            sign['logoSha256']='0'*64
            rejected=d/'rejected.mp4'
            with self.assertRaisesRegex(ValueError,'source-changed'):
                worker.run(str(original),str(rejected),dict(sign=sign))
            self.assertFalse(rejected.exists())
            silent=d/'silent.mp4'; silent_out=d/'silent-out.mp4'; source(silent,45,road=True,with_audio=False)
            sign['logoSha256']=hashlib.sha256(logo.read_bytes()).hexdigest()
            self.assertFalse(worker.run(str(silent),str(silent_out),dict(sign=sign))['hasAudio'])

            text_out=d/'text-out.mp4'
            sign.update(text='路',logoPath=None,logoSha256=None)
            worker.run(str(silent),str(text_out),dict(sign=sign))
            before,after=pixels(silent),pixels(text_out)
            self.assertGreater(np.mean(np.abs(after[3][8:24,32:48].astype('int16')-
                                              before[3][8:24,32:48].astype('int16'))),5)

    def test_occlusion_middle_and_departure(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d); original=d/'source.mp4'; output=d/'result.mp4'; logo=d/'logo.png'
            source(original,75)
            Image.new('RGBA',(8,8),(20,230,20,255)).save(logo)
            box=dict(x=.375,y=.375,width=.25,height=.25)
            covered=dict(x=.375,y=.375,width=.25,height=.25)
            sign=dict(text=None,logoPath=str(logo),logoSha256=hashlib.sha256(logo.read_bytes()).hexdigest(),
                start=0,end=1,backplate=False,keys=[dict(seconds=0,box=box,occlusion=None),
                dict(seconds=.375,box=box,occlusion=covered),dict(seconds=.75,box=box,occlusion=None)])
            worker.run(str(original),str(output),dict(sign=sign)); frames=pixels(output)
            for i in (0,6): self.assertGreater(int(frames[i][30,30,1]),int(frames[i][30,30,0])+50)
            self.assertGreater(int(frames[3][30,30,0]),int(frames[3][30,30,1])+40)
            self.assertEqual(audio_hash(original),audio_hash(output))

    def test_separate_voice_keeps_source_and_peak_location(self):
        with tempfile.TemporaryDirectory() as d:
            original=Path(d)/'source.mp4'; source(original,75)
            report=studio.review(str(original),{'expectAudio':True,'skipMotionBreak':True})
            self.assertTrue(report['hasAudio']); self.assertGreater(report['peak'],0)
            self.assertTrue(.20 <= report['audioPeakSeconds'] <= .36, report['audioPeakSeconds'])
            clip=studio.describe({'path':str(original)})
            base=studio.decode_audio(str(original),clip['origin'],studio.RATE)
            voice=np.full((2,1000),.1,dtype=np.float32)
            _,mixed=studio.mix_audio(clip,0,8,8,{'keepLevel':True,'strictSourceLevel':True},None,[(24000,voice)])
            np.testing.assert_allclose(mixed[:,:24000],base[:,:24000],atol=1e-7)
            np.testing.assert_allclose(mixed[:,24000:25000]-base[:,24000:25000],voice,atol=1e-6)
            with self.assertRaisesRegex(ValueError,'audio-clipping'):
                studio.mix_audio(clip,0,8,8,{'keepLevel':True,'strictSourceLevel':True},None,[(12000,np.ones((2,1000),dtype=np.float32))])

if __name__ == '__main__': unittest.main()
