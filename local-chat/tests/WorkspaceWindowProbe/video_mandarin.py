"""Offline voice regression. Run with the same interpreter as the video worker and an isolated output directory."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import time
import wave

import numpy as np


def check(args):
    args.out.mkdir(parents=True,exist_ok=False)
    service=Path(__file__).resolve().parents[2]/'src/QwenLocalChat.Core/VideoStudioWorker.py'
    voice=args.engine.resolve()
    manifest=(voice/'files.json').read_bytes()
    assert hashlib.sha256(manifest).hexdigest()=='9a73bf0a1d66ab67362392f0a1dade1e29ed3e3676c070788e5a7a4df10a9b56'
    cases={}
    result=dict(worker=hashlib.sha256(service.read_bytes()).hexdigest(),engine=hashlib.sha256(manifest).hexdigest(),tests=cases)
    def save(status):
        (args.out/'receipt.json').write_text(json.dumps(dict(result,status=status),indent=2,ensure_ascii=False),encoding='utf8')
    def run(name,lines,*,limit=10,error=None,folder=voice,engine='kokoro-zh-19'):
        request=dict(operation='mandarin',engine=engine,voiceRoot=str(folder),
            cues=[dict(text=t,start=i*limit,end=(i+1)*limit) for i,t in enumerate(lines)])
        start=time.monotonic()
        p=subprocess.run([sys.executable,'-I','-B','-X','utf8',str(service)],input=json.dumps(request).encode(),
                         stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=150)
        item=cases[name]=dict(elapsed=round(time.monotonic()-start,2),code=p.returncode,diagnostic=p.stderr.decode('utf8','replace')[-280:])
        save('running')
        if error:
            assert p.returncode==2 and not p.stdout and item['diagnostic'].strip().splitlines()[-1]==error,item
            print(name,error,flush=True)
            return
        assert p.returncode==0,item
        data=json.loads(p.stdout)
        assert len(data)==len(lines)
        item['samples']=[]
        for i,s in enumerate(data):
            blob=base64.b64decode(s,validate=True)
            with wave.open(io.BytesIO(blob),'rb') as wav:
                assert wav.getnchannels()==1 and wav.getframerate()==24000 and wav.getsampwidth()==2
                pcm=np.frombuffer(wav.readframes(wav.getnframes()),dtype='<i2').astype('f4')/32768
                assert len(pcm)==wav.getnframes()
            peak=float(np.max(abs(pcm)))
            rms=float(np.sqrt(np.mean(pcm**2)))
            assert .05<peak<.98 and .01<rms<.35 and .5<len(pcm)/24000<=limit
            samples=np.flatnonzero(abs(pcm)>.004)
            assert samples[0]>=3400 and len(pcm)-samples[-1]>=3400
            (args.out/f'{name}-{i+1}.wav').write_bytes(blob)
            item['samples'].append(dict(text=lines[i],seconds=len(pcm)/24000,peak=peak,rms=rms,sha256=hashlib.sha256(blob).hexdigest()))
        print(name,[round(v['seconds'],3) for v in item['samples']],flush=True)
    first=['小猫想知道，太阳每天去哪儿睡觉？','它沿着斑马线，朝晚霞的方向走。','原来，太阳的床就在大海那头。']
    run('story',first)
    run('rain',['雨停了。','你听，屋檐上还有水滴落下来。'])
    run('too-long',['这句话必须说完整，不能只播放第一个字。'],limit=.25,error='voice-too-long')
    run('foreign',['How far is the sea?'],error='voice-language')
    run('empty',['  '],error='missing-script')
    run('missing',first,error='no-natural-voice',folder=args.out.resolve()/'missing')
    run('unknown',first,error='no-natural-voice',engine='unknown')
    # Build an inert, damaged copy. Never import code from that copy or touch a live voice pack.
    damaged=args.out.resolve()/'fixture'
    damaged.mkdir()
    (damaged/'files.json').write_bytes(manifest)
    for name in json.loads(manifest):
        f=damaged/name
        assert f.resolve().is_relative_to(damaged)
        f.parent.mkdir(exist_ok=True,parents=True)
        f.write_bytes(b'changed')
    run('damaged',first,error='no-natural-voice',folder=damaged)
    (damaged/'files.json').write_bytes(b'{}')
    run('altered-index',first,error='no-natural-voice',folder=damaged)
    assert (voice/'files.json').read_bytes()==manifest and not list(voice.rglob('*.pyc'))
    save('pass')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--engine',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    check(p.parse_args())
