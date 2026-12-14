"""Replay a real AAC video through a loopback fixture. No inference, no system audio."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
import traceback
import uuid
from pathlib import Path

import win32con
import win32service
import run
from footer_actions import wait_until
from video_real_e2e import read_session
from video_version_failures import SERVER
from window_layout import normal_close


def digest(file):
    return hashlib.sha256(Path(file).read_bytes()).hexdigest()


def decode(runtime, file):
    code = """import sys,hashlib,json,av
with av.open(sys.argv[1],options={'protocol_whitelist':'file'}) as c:
    h=hashlib.sha256()
    n=0
    for f in c.decode(video=0):
        h.update(f.to_ndarray(format='rgb24').tobytes())
        n+=1
    print(json.dumps(dict(picture=h.hexdigest(),frames=n,audio=len(c.streams.audio))))
"""
    return json.loads(subprocess.check_output([runtime,'-I','-B','-c',code,str(file)],text=True,timeout=45))


def verify(args, result):
    runtime = str(args.comfy / '.venv/Scripts/python.exe')
    name = 'VideoSilent-' + uuid.uuid4().hex
    desk = win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, None)
    try:
        with tempfile.TemporaryDirectory(prefix='silent-',ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            c = run.Client(args.exe,root,False,desktop=(name,desk))
            server = subprocess.Popen([runtime,'-I','-B','-c',SERVER,str(root)])
            try:
                deadline = time.monotonic() + 20
                while not (root/'port').exists():
                    assert server.poll() is None and time.monotonic() < deadline
                    time.sleep(.1)
                port = int((root/'port').read_text())
                # A profile must keep output below its own Comfy root. Reuse the real
                # interpreter and libraries without writing into the live model tree.
                stub = root / 'stub'
                env = stub / '.venv'
                (env/'Scripts').mkdir(parents=True)
                packages = env/'Lib/site-packages'
                packages.mkdir(parents=True)
                shutil.copyfile(runtime,env/'Scripts/python.exe')
                shutil.copyfile(args.comfy/'.venv/pyvenv.cfg',env/'pyvenv.cfg')
                (packages/'runtime.pth').write_text(str(args.comfy/'.venv/Lib/site-packages')+'\n',encoding='utf8')
                subprocess.run([env/'Scripts/python.exe','-I','-B','-c','import av'],check=True,timeout=10)
                output = stub / 'output'
                output.mkdir()
                def configure(home):
                    file = home / 'runtime/video-model-profiles.json'
                    profile = run.get(file)
                    profile['profiles'][0]['Service'].update(bindHost='127.0.0.1',port=port,comfyUiRoot=str(stub),
                        outputDirectory=str(output),BaseUri=f'http://127.0.0.1:{port}/')
                    run.put(file,profile)
                c.start(configure=configure)
                c.resize(1050,810)
                c.click('VideoModeItem')
                store = root/'local-chat/data/video-sessions.json'
                job = store.parent/'video-job-runtime.json'
                original = decode(runtime,args.video)
                assert original['audio'] and original['frames'] > 0
                result.update(original=original,source=str(args.video),sourceHash=digest(args.video))
                clip = args.video
                for kind,note,count in [('ambient','横屏 16:9，自然纪录片风格。清晨的高山湖面映出雪峰，几缕薄雾缓慢掠过水面，镜头固定，无人物，无配乐。',1),
                                        ('silence','做个5秒的短片，竖屏 9:16，水彩动画。一只橙白小猫在花园石阶上向镜头方向轻快走两步，尾巴轻摆，镜头固定，全片静音，无配乐。',3),
                                        ('already','一只橙白小猫抬起爪子，全片静音。',4)]:
                    source = output/(kind+'.mp4')
                    shutil.copyfile(clip,source)
                    (root/'scenario').write_text(kind)
                    c.set_value('VideoPromptInput',note)
                    time.sleep(.65)
                    plan = c.req('video-plan')
                    assert plan['primary'] == '生成视频',plan
                    c.click('StartVideoButton')
                    wait_until(c,lambda:(root/(kind+'.json')).exists(),seconds=20)
                    wait_until(c,lambda:not job.exists() and read_session(store).get('lastPrompt')==plan['assembled'],seconds=35)
                    s = read_session(store)
                    result[kind] = dict(status=s.get('lastStatus'),error=s.get('lastError'),count=len(s['versions']),plan=plan)
                    assert len(s['versions'])==count and not s.get('lastError'),result[kind]
                    v = s['versions'][-1]
                    assert s['selectedVersionId']==v['id'] and s['lastOutputPath']==v['outputPath']
                    assert s['draftPrompt']==note and digest(source)==digest(clip)
                    graph = run.get(root/(kind+'.json'))
                    assert graph['5']['inputs']['prompt']==plan['assembled']
                    if kind == 'ambient':
                        assert 'Quiet room tone' not in plan['assembled'] and Path(v['outputPath'])==source
                    elif kind == 'silence':
                        assert v['edit']['parentId']==s['versions'][-2]['id'] and v['edit']['changes']['mute']
                        assert not v['edit']['hasAudio'] and not v.get('request') and digest(v['outputPath'])==v['outputSha256']
                        clip = args.out/'silent.mp4'
                        shutil.copyfile(v['outputPath'],clip)
                        result['decoded'] = decode(runtime,clip)
                        assert result['decoded']==dict(original,audio=0)
                        c.shot(args.out/'selected.png')
                    else:
                        assert Path(v['outputPath'])==source and v.get('request')
                normal_close(c)
            except Exception:
                if c.process:
                    try: c.shot(args.out/'error.png')
                    except Exception: pass
                raise
            finally:
                (root/'done').touch()
                c.stop()
                server.wait(timeout=8)
    finally:
        desk.CloseDesktop()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for key in ('exe','comfy','video','out'):
        p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    result=dict(exe=str(a.exe),ui=digest(a.exe.with_suffix('.dll')),core=digest(a.exe.parent/'QwenLocalChat.Core.dll'))
    try:
        verify(a,result)
        result['status']='PASS'
    except Exception:
        result.update(status='FAIL',trace=traceback.format_exc())
        raise
    finally:
        run.put(a.out/'receipt.json',result)
