"""Offline quality review tests. Decodes real video and synthetic full timelines without playback."""
import argparse
import json
from pathlib import Path
import runpy
from fractions import Fraction

import av
import numpy as np


def signal(path, faulty=False, quiet=False, still=False, dark=False, pan=False, reverse=False):
    texture=np.random.default_rng(207).integers(30,220,(128,192,1),dtype=np.uint8)
    with av.open(str(path), 'w') as out:
        video = out.add_stream("libx264", rate=24, options={"crf":"12"})
        video.width, video.height, video.pix_fmt = 192, 128, "yuv420p"
        sound = None if quiet else out.add_stream("aac", rate=48000)
        if sound:
            sound.layout = 'mono'
        for i in range(96):
            pixels=np.zeros((128,192,3),dtype=np.uint8)
            pixels[:]= (11,16,28) if dark else (84,112,156)
            if pan:pixels[:]=np.roll(texture,i,axis=1)
            x = 30 if still or (faulty and 48<=i<82) else i
            if reverse:x=138-i
            pixels[36:92,x:x+46]=(26,40,49) if dark else (191,221,250)
            if faulty and i==11:
                pixels[:]=255
            if faulty and 24<=i<30:
                pixels[:]=0
            frame=av.VideoFrame.from_ndarray(pixels, format="rgb24")
            frame.pts, frame.time_base = i, Fraction(1,24)
            out.mux(video.encode(frame))
        out.mux(video.encode())
        if sound:
            for i in range(0,192000,2000):
                pcm=np.sin(2*np.pi*550*(i+np.arange(2000))/48000)*(.0 if faulty else .2)
                wave=av.AudioFrame.from_ndarray(pcm.reshape(1,-1).astype("float32"),format="fltp",layout="mono")
                wave.pts, wave.sample_rate, wave.time_base=i,48000,Fraction(1,48000)
                out.mux(sound.encode(wave))
            out.mux(sound.encode())


def exercise(args):
    review=runpy.run_path(str(args.worker))['review']
    args.out.mkdir(parents=True,exist_ok=False)
    reports={}
    for name,params,request in [
            ('normal',{},dict(expectAudio=True,expectMotion=True)),
            ('dark',dict(quiet=True,dark=True,still=True),dict(expectAudio=False)),
            ('damaged',dict(faulty=True),dict(expectAudio=True,expectMotion=True)),
            ('silent',dict(quiet=True),dict(expectAudio=True)),
            ('camera',dict(pan=True),dict(stillCamera=True)),
            ('opposite',dict(reverse=True),dict(direction=1,stillCamera=True)),
            ('intended',dict(reverse=True),dict(direction=-1,stillCamera=True)),
            ('muted',{},dict(expectAudio=False)),
            ('seams',dict(still=True),dict(cuts=[1,2,3],expectMotion=True))]:
        path=args.out/(name+'.mp4')
        signal(path,**params)
        result=review(str(path.resolve()),request)
        assert result['frames']==96 and abs(result['durationSeconds']-4)<.001, result
        flags={it['code']:it['seconds'] for it in result["issues"]}
        if name=='damaged':
            assert {'black','flash','freeze','quiet'}<=flags.keys(),flags
            assert .95<=flags['black']<=1.05 and .4<=flags['flash']<=.5 and 1.95<=flags['freeze']<=2.1,flags
        elif name=='silent':
            assert set(flags)=={'missing-audio'},flags
        elif name=='muted':
            assert set(flags)=={'unexpected-audio'},flags
        elif name=='camera':
            assert set(flags)=={'camera'},flags
        elif name=='opposite':
            assert set(flags)=={'direction'},flags
        elif name=='seams':
            assert len([f for f in result["issues"] if f["code"]=="cut"])==3,flags
        else:
            assert not flags,(name,flags)
        reports[name]=result
    for source in args.real:
        result=review(str(source.resolve()),dict(expectMotion=True,expectAudio=True,faceSamples=True))
        assert len(result.pop('samples',[]))>=3
        reports[source.parent.name]=result
    (args.out/'checks.json').write_text(json.dumps(reports,indent=2),encoding='utf8')
    print(json.dumps({k:[i['code'] for i in v['issues']] for k,v in reports.items()}))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--worker',type=Path,required=True)
    parser.add_argument('--real',nargs='*',type=Path,default=[])
    exercise(parser.parse_args())
