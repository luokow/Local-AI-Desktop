"""Open the original voiced project on a silent desktop. Check real review buttons and re-dubbing."""
import argparse
import json
import os
import shutil
import time
from pathlib import Path
import run
from video_film_fixture import read
from video_studio import sha,play
from video_versions_real import state
from footer_actions import wait_until
from window_layout import normal_close


def verify(args):
    args.out.mkdir(exist_ok=False,parents=True)
    source=args.user.resolve()
    original=source/'local-chat/data/video-sessions.json'
    prior=read(original)
    oldhash=sha(original)
    s=prior['sessions'][0]
    assert s['title']=='小猫去看海' and len(s['versions'])==7
    assert prior['activeId']==s['id'] and s['selectedVersionId']==s['versions'][-1]['id']
    assert s['versions'][-1]['edit']['film']['subsequent'][-1]['narration']
    assert all(sha(v['outputPath'])==v['outputSha256'] for v in s['versions'])
    work=args.work.resolve()
    work.mkdir(exist_ok=False,parents=True)
    assert work!=source and not work.is_relative_to(source)
    data=work/'local-chat/data'; data.mkdir(parents=True)
    (work/'runtime').mkdir()
    for rel in ['local-chat/data/video-sessions.json','local-chat/data/settings.json',
                'runtime/video-model-profiles.json','runtime/video-service.json']:
        shutil.copyfile(source/rel,work/rel)
    # Simulate an upgrade with the prior cache present, never altering that cache.
    if (original.parent/'video-reviews').is_dir():
        shutil.copytree(original.parent/'video-reviews',data/'video-reviews')
    cache={k.name:sha(k) for k in (data/'video-reviews').glob('*.json')}
    runtime=data/'video-job-runtime.json'
    def current():return read(data/'video-sessions.json')['sessions'][0]
    class Private(run.Client):
        def prepare_fixture(self,configure=None,*,preserve_settings=False):
            env=dict(os.environ,LOCAL_AI_FRAME_TEST=str(self.dir),LOCAL_AI_RELEASE_TEST='1',
                     DOTNET_STARTUP_HOOKS=str(run.HOOK),LOCAL_AI_USER_ROOT=str(work))
            for key in ('QWEN_LOCAL_CHAT_ROOT','LOCAL_AI_VIDEO_TOOLS'):env.pop(key,None)
            return env
    c=Private(args.exe,work,False)
    report=dict(exe=str(args.exe),exeSHA=sha(args.exe),mode='prior' if args.prior else 'current',
                sourceSHA=oldhash,status='started',oldCache=cache)
    request='配音太机械了，换自然一点'
    try:
        c.start()
        c.resize(1170,830)
        wait_until(c,lambda:'VideoPromptInput' in c.req('rects')['bounds'],seconds=20)
        report['playing']=play(c)
        c.click('ReviewVideoButton')
        wait_until(c,lambda:c.req('video-review')['open'],seconds=70)
        review=report['review']=c.req('video-review')
        bad=[q for q in review['points'] if '细节持续闪动' in q['name']]
        assert len([q for q in review['points'] if '镜开始' in q['name']])==2
        if args.prior:assert not bad
        else:assert len(bad)==1,review
        jump=bad[0] if bad else review['points'][0]
        c.req('click',jump['id'])
        wait_until(c,lambda:not c.req('video-review')['open'])
        time.sleep(.55)
        position=report['seek']=c.req('video-position','VideoPreview')
        if not args.prior:
            assert 7.3<=position['seconds']<9.96 and position['state']=='Paused',position
        for n,identity in cache.items():assert sha(data/'video-reviews'/n)==identity
        if not args.prior:assert any(p.name not in cache for p in (data/'video-reviews').glob('*.json'))
        if not args.prior:
            constraints=report['constraints']={}
            for key,command,expected in [
                ('noRecording','换回 MiniMax-H3 配音','没有与这份文稿逐句对应的 H3 录音'),
                ('englishExplicit','加自然配音「The rain is over.」','需要中文文稿'),
                ('englishAuto','加旁白「The rain is over.」','系统配音'),
                ('chineseAuto','加旁白「水面又安静了。」','中文自然配音'),
                ('chineseExplicit','加系统配音「水面又安静了。」','系统配音'),
                ('mixed','加配音「水面又安静了。Listen!」','系统配音'),
                ('symptom','视频的声音听着太机械了','只换配音')]:
                c.set_value('VideoPromptInput',command)
                time.sleep(.52)
                preview=constraints[key]=c.req('video-plan')
                assert expected in preview['preview'],(command,preview)
                assert preview['primary']==('查看说明' if key in ('noRecording','englishExplicit') else '另存新版')
                assert len(current()['versions'])==7 and not runtime.exists()
        c.set_value('VideoPromptInput',request)
        time.sleep(.75)
        plan=report['preview']=c.req('video-plan')
        print(position,plan['primary'],plan['preview'],flush=True)
        if args.prior:
            assert '只换配音' not in plan['preview'] and not runtime.exists()
            assert len(current()['versions'])==7
        else:
            assert plan['primary']=='另存新版' and '自然配音' in plan['preview'] and '只换配音' in plan['preview']
            assert not plan.get('warning')
            c.click('StartVideoButton')
            t=time.monotonic()
            while time.monotonic()-t<210:
                assert not runtime.exists()
                now=current()
                if len(now.get('versions',[]))==8:break
                if now.get('lastError'):raise AssertionError(now['lastError'])
                time.sleep(.2)
            else:raise AssertionError(state(c,'VideoJobStatus'))
            report['elapsed']=time.monotonic()-t
            report['after']=play(c)
            v=now['versions'][-1]
            assert v['edit']['durationSeconds']==30 and v['edit']['hasAudio']
            assert v['edit']['parentId']==s['selectedVersionId']
            assert s['draftPrompt']==now['draftPrompt'] and now['selectedVersionId']==v['id']
            assert all(old['id']==new['id'] and sha(new['outputPath'])==old['outputSha256']
                       for old,new in zip(s['versions'],now['versions'][:7],strict=True))
            before=s['versions'][-1]['edit']['film']
            after=v['edit']['film']
            assert before['scenes']==after['scenes'] and before['finish']==after['finish']
            saved=after['subsequent'][-1]
            assert saved['voiceEngine']=='kokoro-zh-19'
            assert {k:v for k,v in saved.items() if k!='voiceEngine'}==before['subsequent'][-1]
            assert sha(v['outputPath'])==v['outputSha256']!=s['versions'][-1]['outputSha256']
            report['voice']=v
            shutil.copyfile(v['outputPath'],args.out/'same-picture-new-voice.mp4')
            c.set_value('VideoPromptInput','换回系统配音')
            wait_until(c,lambda:'系统配音' in c.req('video-plan')['preview'])
            report['revert']=c.req('video-plan')
            assert report['revert']['primary']=='另存新版' and not runtime.exists()
            assert not list(data.rglob('voice-*.wav'))
        assert sha(original)==oldhash
        normal_close(c)
        report.update(status='pass',submissions=0)
    except Exception as ex:
        report.update(status='failed',error=str(ex))
        raise
    finally:
        run.put(args.out/'receipt.json',report)
        c.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for opt in ['exe','user','out','work']:p.add_argument('--'+opt,type=Path,required=True)
    p.add_argument('--prior',action='store_true')
    verify(p.parse_args())
