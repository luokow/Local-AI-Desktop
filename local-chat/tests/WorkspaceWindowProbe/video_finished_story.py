"""Test the actual portable video build with an example film, with no developer root and no model dispatch."""
import argparse
from pathlib import Path
import os,sys,time
import run
from video_studio import play,sha
from video_versions_real import state
from video_film_fixture import read
from window_layout import normal_close
from footer_actions import wait_until


def verify(args):
    args.out.mkdir(parents=True,exist_ok=False)
    root=args.exe.parent.parent.resolve()
    assert args.exe.parent.name.startswith('LocalAI-') and (args.exe.parent/'release-manifest.json').exists()
    if args.user:
        assert args.user.parent.name=='temp' and args.user.name=='post-user'
        assert args.user.resolve().parent.parent==root.parent
    assert not args.revised or not args.user
    release=read(args.exe.parent/'release-manifest.json')['Version']
    if args.revised:
        assert release in ('1.0.13.2','1.0.13.3')
    revised_root='video-user-1303' if release=='1.0.13.3' else 'video-user-1302'
    user=args.user or root/(revised_root if args.revised else 'video-user')
    data=user/'local-chat/data'
    store=data/'video-sessions.json'
    rt=data/'video-job-runtime.json'
    assert not rt.exists() and store.is_file() and not (user/'workspace.txt').exists()
    assert read(data/'settings.json')['startup_model']=='none'
    def current():
        d=read(store)
        return next((s for s in d.get('sessions',[]) if s['id']==d['activeId']),{})
    original=current()
    assert original['title']=='小猫去看海'
    assert original['versions'][-1]['edit']['durationSeconds']==30
    assert not args.finish or args.user
    assert len(original['versions'])>=4
    assert all(sha(v['outputPath'])==v['outputSha256'].lower() for v in original['versions'])
    class PortableClient(run.Client):
        def prepare_fixture(self,configure=None,*,preserve_settings=False):
            env=dict(os.environ,LOCAL_AI_FRAME_TEST=str(self.dir),LOCAL_AI_RELEASE_TEST="1",DOTNET_STARTUP_HOOKS=str(run.HOOK))
            for key in ('QWEN_LOCAL_CHAT_ROOT','LOCAL_AI_USER_ROOT','LOCAL_AI_VIDEO_TOOLS'):env.pop(key,None)
            if args.user:env['LOCAL_AI_USER_ROOT']=str(user)
            return env
    control=args.out/'controller'
    control.mkdir()
    c=PortableClient(args.exe,control,False)
    proof=dict(exe=str(args.exe),exeSha=sha(args.exe),uiSha=sha(args.exe.with_name('QwenLocalChat.WinUI.dll')),
               user=str(user),direct=not args.user,initial=original['selectedVersionId'])
    def note(label):
        info=play(c)
        summary=state(c,'VideoResultDetailText')
        assert '30 ' in summary,summary
        proof[label]=dict(detail=summary,play=info,selection=current()['selectedVersionId'])
    try:
        c.start()
        c.resize(1180,842)
        wait_until(c,lambda:'VideoPromptInput' in c.req('rects')['bounds'],seconds=20)
        note('open')
        draft=state(c,'VideoPromptInput')
        assert draft==original['draftPrompt'] and '小猫' in draft
        if args.finish:
            c.set_value('VideoPromptInput',args.finish)
            wait_until(c,lambda:c.req('video-plan')['primary']=='另存新版',seconds=15)
            plan=proof['plan']=c.req('video-plan')
            assert '配音' in plan['preview'] and '字幕' in plan['preview'] and not plan.get('warning'),plan
            c.click('StartVideoButton')
            t=time.monotonic()
            while time.monotonic()-t<160:
                assert not rt.exists(),"Postprocessing submitted a generation job"
                if len(current().get('versions',[]))>len(original['versions']):break
                time.sleep(.1)
            else:raise AssertionError(state(c,'VideoJobStatus'))
            proof['postSeconds']=time.monotonic()-t
            note('narrated')
            assert state(c,'VideoPromptInput')==draft
            v=current()['versions'][-1]
            assert v['edit']['hasAudio'] and v['edit']['durationSeconds']==30
            assert sha(v['outputPath'])==v['outputSha256'].lower()
            proof['post']=v
        else:
            v=original['versions'][-1]
            assert Path(v['outputPath'])==root/('小猫去看海（修订增强版）.mp4' if args.revised else '小猫去看海.mp4')
            if args.revised:
                vs=original['versions']
                assert len(vs)==12 and original['selectedVersionId']==v['id']
                assert (v['edit']['width'],v['edit']['height'])==(1024,576)
                assert v['edit']['film']['subsequent'][-1]['voiceEngine']=='minimax-h3-recording'
                assert vs[9]['edit']['film']['subsequent'][-1]['voiceEngine']=='kokoro-zh-19'
                assert all(sha(t['path'])==t['sha256'] for t in v['edit']['film']['h3Recordings'])
                assert [x['clipId'] for x in v['edit']['film']['scenes']]==[vs[i]['id'] for i in (7,4,2)]
            assert len(v['edit']['film']['scenes'])==3 and v['edit']['hasAudio']
            c.shot(args.out/'opened.png')
            c.click('ReviewVideoButton')
            wait_until(c,lambda:c.req('video-review')['open'],seconds=90 if args.revised else 40)
            review=proof['review']=c.req('video-review')
            review['detail']=state(c,'VideoReviewSummary')
            assert '720' in review['detail'] and '30 ' in review['detail'],review['detail']
            assert any('第 2 镜开始' in x['name'] for x in review['points'])
            if args.revised:
                assert not any('细节持续闪动' in x['name'] for x in review['points']),review
            jump=next(x['id'] for x in review['points'] if '第 3 镜开始' in x['name'])
            c.req('click',jump)
            wait_until(c,lambda:not c.req('video-review')['open'])
            time.sleep(.45)
            pos=proof['seek']=c.req('video-position','VideoPreview')
            assert abs(pos['seconds']-20)<.08 and pos['state']=='Paused',pos
            c.shot(args.out/'sunset.png')
            # Read a real edit proposal, then restore the sample prompt without submitting.
            if args.revised:
                c.set_value('VideoPromptInput','换回系统配音')
                wait_until(c,lambda:'只换配音' in c.req('video-plan')['preview'])
                proof['voice']=c.req('video-plan')
                assert '系统配音' in proof['voice']['preview'] and proof['voice']['primary']=='另存新版'
                assert not rt.exists()
            c.set_value('VideoPromptInput','只重拍第一镜，让小猫在门外侧身停下' if args.revised else '只重拍第二镜，让小猫放慢脚步')
            wait_until(c,lambda:c.req('video-plan')['primary']=='重拍一镜',seconds=10)
            proof['retake']=c.req('video-plan')
            c.set_value('VideoPromptInput',draft)
            wait_until(c,lambda:c.req('video-plan')['primary']=='生成 3 镜')
            assert current()['selectedVersionId']==v['id']
            assert not rt.exists()
        normal_close(c)
        settled=current()
        assert settled['draftPrompt']==draft
        expected=len(original['versions'])+int(bool(args.finish))
        assert len(settled['versions'])==expected
        assert all(sha(v['outputPath'])==v['outputSha256'].lower() for v in settled['versions'])
        assert not rt.exists() and not list((data/'video-clips').glob('voice-*.wav'))
        assert not list(data.glob('*.corrupt-*'))
        proof['final']=settled['selectedVersionId']
        proof['status']='pass'
        print(proof['status'],proof['open']['detail'],expected,proof.get('postSeconds'),flush=True)
    except Exception:
        if c.process:
            try:
                proof['message']=state(c,'VideoJobStatus')
                c.shot(args.out/'error.png')
                print(proof['message'],flush=True)
            except Exception:pass
        raise
    finally:
        run.put(args.out/'receipt.json',proof)
        c.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for key in ('exe','out'):p.add_argument('--'+key,type=Path,required=True)
    p.add_argument('--user',type=Path)
    p.add_argument('--finish')
    p.add_argument('--revised',action='store_true')
    verify(p.parse_args())
