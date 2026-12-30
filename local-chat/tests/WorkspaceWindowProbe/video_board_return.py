"""Trace a two-panel still preview, local lettering, and an isolated shot replacement."""
from pathlib import Path
import argparse
import hashlib
import shutil
import tempfile
import time
import traceback

import run
from footer_actions import wait_until
from video_clip_edit import offline_processor
from operations import wait_for_workspace
from window_layout import normal_close
from PIL import Image

def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def available(c):
    visible=c.req('interactive-rects')['bounds']
    # The playback layout keeps clip actions behind a menu.
    route='ContinueVideoClipButton' if 'ContinueVideoClipButton' in visible else 'ClipMenuButton'
    keys=('StudioShot','VideoShotStripRetakeButton',route)
    if 'CancelVideoClipButton' in visible or any(k not in visible for k in keys):return None
    return keys if all(c.info(k)['enabled'] for k in keys) else None

def verify(exe, out, comfy, processor):
    home = out / 'fixture'
    data = home / 'local-chat/data'
    vids = data / 'video-sessions.json'
    pics = data / 'image-sessions.json'
    studio = data / 'creative-studio.json'
    configure = offline_processor(processor, comfy / ".venv")
    a, b = 'a'*32, 'b'*32
    generated = data / 'generated-images'
    report = dict(status='STARTED', actions=[], observations=[], app=run.sha(exe), script=sha(Path(__file__)))
    inputs = report['inputs'] = {}
    def offline(root):
        assert root == home
        configure(root)
        (data / 'ui-language.txt').write_text('zh-CN', encoding='utf8')

    def seed(root):
        offline(root)
        generated.mkdir()
        rows = []
        for key, color in [(a, '#6251a2'), (b, '#e4cf8b')]:
            path = generated / (key + '.png')
            Image.new('RGB', (480, 640), color).save(path)
            inputs[key] = sha(path)
            rows.append(dict(id=key, frameId=key, seriesId=a, state='Completed', prompt='同名画面',
                draft='原稿'+key[0], settings=dict(width=480, height=640, steps=4, cfg=1, seed=-1),
                result=dict(seed=1, elapsed=1, sha256=inputs[key])))
        run.put(pics, dict(activeId=a, sessions=rows, frameOrder=[a,b], choice={}, previousChoice={}))

    def wait(f, seconds=16):
        return wait_until(c, f, seconds=seconds)

    def ids():
        return c.req('interactive-rects')['bounds']

    def click(key):
        wait(lambda: key in ids() and c.info(key)['enabled'])
        c.click(key)
        report['actions'].append(key)

    def primary():
        wait(lambda: c.req('dialog-primary-enabled')['enabled'])
        assert c.req('dialog-choice','primary')['result']=='Primary'
        report['actions'].append('primary')

    def image_works():
        row = wait(lambda: {'StudioAction','ImageHomeMore'} & ids().keys())
        if 'StudioAction' in row:
            click('StudioAction')
        else:
            click('ImageHomeMore')
            click('StudioHomeWork')

    def active(path):
        if not path.exists():
            return {}
        d = run.get(path)
        return next((s for s in d['sessions'] if s['id']==d['activeId']), {})

    def video():
        return active(vids)

    def image_origin():
        return (active(pics).get('local') or {}).get('origin')

    def stage(name):
        log = out / name
        log.mkdir()
        record = {}
        for p in (vids, pics, studio):
            if p.is_file():
                shutil.copyfile(p,log/p.name)
                record[p.name]=sha(log/p.name)
        for k, h in inputs.items():
            assert sha(generated / (k+'.png')) == h
        assert not (data/'video-job-runtime.json').exists() and not (home/'received.jsonl').exists()
        report['observations'].append(dict(name=name,files=record))
        run.put(out/'progress.json',report)
        print('checked',name,flush=True)

    def played(version, count):
        wait(lambda: video().get('selectedVersionId') == version and len(video()['versions']) == count)
        wait(lambda: 'VideoShotStripToggle' in ids(),24)
        if 'VideoShotStripShot_2' not in ids():
            click('VideoShotStripToggle')
        wait(lambda: 'VideoShotStripShot_2' in ids() and 'StudioShot' in ids())
        native = wait(lambda: (x if (x:=c.req('video-position','VideoPreview'))['duration'] > 0 and x['width'] > 0 else None))
        assert 1.999 <= native['duration'] <= 2.001 and native['state']=='Paused'
        native["controls"] = list(wait(lambda: available(c)))
        assert c.req("selected", "VideoVersionPicker")["id"] == version
        return native

    def controls():
        keys=('StudioShot','VideoShotStripRetakeButton','VideoShotStripShot_2',
              'ContinueVideoClipButton' if 'ContinueVideoClipButton' in ids() else 'ClipMenuButton')
        return dict(enabled={k:c.info(k)['enabled'] for k in keys},
                    choice=c.req('value','VideoShotStripStatus')['value'],
                    current=video()['selectedVersionId'],elapsed=round(time.monotonic()-started,2))

    def check_files(session):
        for item in session['versions']:
            path = Path(item['outputPath'])
            assert path.resolve().is_relative_to(home) and sha(path) == item['outputSha256']

    def app():
        client = run.Client(exe, home, False)
        client.extra_env.update(LOCAL_AI_NO_NETWORK="1", LOCAL_AI_USER_ROOT=str(home / "private"))
        return client

    c = app()
    try:
        c.start(configure=seed)
        wait_for_workspace(c)
        c.resize(1230,900)
        click('ImageDockButton')
        wait(lambda: 'ImagePrompt' in ids())
        image_works()
        click('StudioBoard')
        for key in (a,b):
            tick='StudioBoardPick'+key
            wait(lambda: tick in ids() and c.info(tick)['enabled'])
            c.req('check',tick,'toggle')
            assert c.req('check',tick)['isChecked']
        primary()
        wait(lambda:'StudioBoardAction2' in ids())
        for i,t in enumerate(('开场','收尾'),1):
            c.set_value('StudioBoardAction'+str(i),t)
            c.set_value('StudioBoardSeconds'+str(i),'1')
        click('StudioBoardPreview')
        wait(lambda: len(video().get('versions') or [])==3,50)
        original=video()
        owner=original['id']
        one,two,old=original['versions']
        started=time.monotonic()
        report['oldPlayer']=played(old['id'],3)
        check_files(original)
        film=old['edit']['film']
        assert film['boardPreview'] and [s['clipId'] for s in film['scenes']]==[one['id'],two['id']]
        assert [s['openingFrame']['sha256'] for s in film['scenes']]==[inputs[a],inputs[b]]
        stage('01-preview')
        report['initialControls']=controls()
        click('VideoShotStripShot_2')
        wait(lambda:'ShotPauseFrame' in c.req('rects')['bounds'])
        click('StudioShot')
        click('StudioToImage')
        wait(lambda:'StudioInstruction' in ids())
        primary()
        wait(lambda: image_origin()=='Frame' and 'ImagePrompt' in ids(),28)
        grabbed=active(pics)
        book=run.get(studio)
        trip,=[t for t in book['trips'] if t['destination']=='Image' and t['source']['session']==owner]
        assert trip['targetSession']==(grabbed.get('frameId') or grabbed['id'])
        assert trip['source']['picture']==grabbed['local']['sha256']
        stage('02-frame')
        if 'ImageRetouch' in ids():
            click('ImageRetouch')
        else:
            click('ImageActions')
            click('CompactImageRetouch')
        wait(lambda:'ArtPrecision' in ids())
        c.expand('ArtPrecision')
        wait(lambda:'ArtSelectionCoordinates' in ids())
        c.set_value('ArtSelectionCoordinates','32,32,256,96')
        click('ArtSelectionAdd')
        c.set_value('StudioLettering','TEST')
        primary()
        wait(lambda:'StudioShowOriginal' in ids())
        primary()
        wait(lambda:image_origin()=='Typeset')
        edited=active(pics)
        assert edited['local']['sha256']!=grabbed['local']['sha256']
        stage('03-lettering')
        image_works()
        click('StudioReturn')
        wait(lambda:'StudioAdopt' in ids())
        row,=[s for s in run.get(studio)['returns'] if s['tripId']==trip['id']]
        assert row['output']['picture']==edited['local']['sha256'] and row['output']['item']==edited['id']
        click('StudioAdopt')
        wait(lambda:'StudioUndo' in ids() and 'StudioBoardReplace' in ids())
        assert row['id'] in run.get(studio)['choices'].values()
        stage('04-adopted')
        click('StudioBoardReplace')
        wait(lambda:len(video().get('versions') or [])==5,55)
        revised=video()
        assert revised['id']==owner and revised['versions'][:3]==original['versions']
        check_files(revised)
        added,new=revised['versions'][3:]
        change=new['edit']['film']
        assert new['edit']['parentId']==change['parentId']==old['id']
        assert change['boardPreview'] and change['scenes'][0]==film['scenes'][0]
        last=change['scenes'][1]
        assert last['replaces']==two['id'] and last['clipId']==added['id']
        assert last['openingFrame']['sha256']==row['output']['picture']
        report['newPlayer']=played(new['id'],5)
        report['replacementControls']=controls()
        stage('05-replaced')
        normal_close(c)
        c = app()
        c.start(configure=offline,preserve_settings=True)
        wait_for_workspace(c)
        c.resize(1230,900)
        if 'VideoPreview' not in ids():click('VideoModeItem')
        report['reopened']=played(new['id'],5)
        for item in (old,new):
            c.select('VideoVersionPicker',item['id'])
            report.setdefault('switched',[]).append((item['id'], played(item['id'],5)))
        normal_close(c)
        assert video()['versions']==revised['versions'] and video()['selectedVersionId']==new['id']
        assert row['id'] in run.get(studio)['choices'].values()
        check_files(video())
        stage('06-reopened')
        report.update(old=old['id'],new=new['id'],trip=trip['id'],chosen=row['id'],status='PASS')
    except Exception:
        report.update(status='FAIL',error=traceback.format_exc())
        try:
            report['visible']=list(ids())
            report['statusText']={k:c.req('value',k).get('value') for k in ('VideoJobStatus','StudioEditHint','StudioBoardHint','VideoShotStripStatus') if k in ids()}
        except Exception:pass
        raise
    finally:
        c.stop()
        run.put(out/'receipt.json',report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for option in ("exe", "out", "comfy"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("This test requires Python assertions")
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output / "fixture").mkdir()
    with tempfile.TemporaryDirectory(dir=output / "fixture", prefix="codec-") as folder:
        verify(args.exe.resolve(), output, args.comfy.resolve(), Path(folder) / "processor")
