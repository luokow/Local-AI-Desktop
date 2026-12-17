"""Switch all delivered cuts on a private desktop. Test using the saved native recordings after a relaunch."""
from pathlib import Path
import argparse, os, shutil, time, wave
import run
from video_versions_real import state
from video_studio import play,sha
from window_layout import normal_close
from footer_actions import wait_until
from video_film_fixture import read


def verify(args):
    exe=args.exe.resolve()
    source=args.user.resolve()
    work=args.work.resolve()
    proof=args.out.resolve()
    assert not work.exists() and not proof.exists()
    assert not work.is_relative_to(source) and not proof.is_relative_to(source)
    assert not proof.is_relative_to(work) and not work.is_relative_to(proof)
    proof.mkdir(parents=True)
    relative=Path('local-chat/data/video-sessions.json')
    prior=sha(source/relative)
    work.mkdir(parents=True)
    session=work/relative
    runtime=session.parent/'video-job-runtime.json'
    for n in [str(relative),'local-chat/data/settings.json','runtime/video-model-profiles.json','runtime/video-service.json']:
        (work/n).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source/n,work/n)
    def current():
        doc=read(session)
        return next(s for s in doc['sessions'] if s['id']==doc['activeId'])
    start=current()
    versions=start['versions']
    assert len(versions)==12 and versions[-1]['id']==start['selectedVersionId']
    assert all(sha(v['outputPath'])==v['outputSha256'] for v in versions)
    class Private(run.Client):
        def prepare_fixture(self,configure=None,*,preserve_settings=False):
            env=dict(os.environ,LOCAL_AI_FRAME_TEST=str(self.dir),LOCAL_AI_RELEASE_TEST='1',DOTNET_STARTUP_HOOKS=str(run.HOOK),
                     LOCAL_AI_USER_ROOT=str(work))
            for key in ['QWEN_LOCAL_CHAT_ROOT','LOCAL_AI_VIDEO_TOOLS']:env.pop(key,None)
            return env
    report=dict(exe=sha(exe),app=sha(exe.with_suffix('.dll')),initial=prior,opens=[],plays={},previews={},status='starting')
    def save():run.put(proof/'receipt.json',report)
    def launch(n):
        root=proof/str(n);root.mkdir()
        c=Private(exe,root,False)
        try:
            c.start();c.resize(1160,844)
            wait_until(c,lambda:'VideoVersionPicker' in c.req('rects')['bounds'],seconds=24)
            report['opens'].append(dict(id=current()['selectedVersionId'],play=play(c)))
            assert state(c,'VideoPromptInput')==start['draftPrompt']
            return c
        except Exception:
            c.stop()
            raise
    def select(index):
        v=versions[index-1]
        if current()['selectedVersionId']!=v['id']:
            client.select('VideoVersionPicker',v['id'])
            wait_until(client,lambda:current()['selectedVersionId']==v['id'],seconds=14)
        assert current()['lastOutputPath']==v['outputPath'] and not runtime.exists()
        time.sleep(.15)
        info=play(client)
        assert info['naturalVideoWidth']==(1024 if index==12 else 512),info
        assert state(client,'VideoPromptInput')==start['draftPrompt']
        report['plays'][str(index)]=dict(id=v['id'],play=info,position=client.req('video-position','VideoPreview'))
        save()
    def preview(tag,words,expected,action='另存新版'):
        client.set_value('VideoPromptInput',words)
        time.sleep(.65)
        p=report['previews'][tag]=client.req('video-plan')
        save()
        assert expected in p['preview'] and p['primary']==action,(tag,p)
        assert not runtime.exists()
    def restore():
        client.set_value('VideoPromptInput',start['draftPrompt'])
        wait_until(client,lambda:client.req('video-plan')['primary']=='生成 3 镜',seconds=12)
    client=None
    try:
        client=launch(1)
        for n in [12,1,2,3,4,5,6,7,8,9,11,10]:
            select(n)
            if n==8:
                preview('mixedOnly','把旁白换成自然配音','文稿','查看说明')
                restore()
            if n==9:
                preview('wrongWords','加 H3 配音和字幕「新的一句话。」','没有与这份文稿','查看说明')
                restore()
            if n==11:
                preview('other','换回系统配音','只换配音')
                restore()
        assert current()['versions']==versions
        normal_close(client);client=None
        client=launch(2)
        assert current()['selectedVersionId']==versions[9]['id']
        preview('restore','换回 MiniMax-H3 配音','H3 配音（已录）')
        client.click('StartVideoButton')
        startat=time.monotonic()
        while time.monotonic()-startat<150:
            assert not runtime.exists()
            now=current()
            if len(now['versions'])==13:break
            if now.get('lastError'):raise AssertionError(now['lastError'])
            time.sleep(.35)
        else:raise TimeoutError(state(client,'VideoJobStatus'))
        v=now['versions'][-1]
        assert now['versions'][:-1]==versions and now['selectedVersionId']==v['id'] and v['edit']['parentId']==versions[9]['id']
        a=versions[9]['edit']['film'];b=v['edit']['film']
        for key in ('scenes','finish','recipe','h3Recordings','original','fps'):assert a.get(key)==b.get(key)
        assert b['subsequent']==[dict(a['subsequent'][0],voiceEngine='minimax-h3-recording')]
        assert sha(v['outputPath'])==v['outputSha256'] and now['draftPrompt']==start['draftPrompt']
        assert Path(v['outputPath']).resolve().is_relative_to(work)
        report['restored']=dict(play=play(client),hash=v['outputSha256'],expected=versions[10]['outputSha256'],elapsed=time.monotonic()-startat)
        if v['outputSha256']!=versions[10]['outputSha256']:
            shutil.copyfile(v['outputPath'],proof/'restored.mp4')
        normal_close(client);client=None

        # A wrong recording and a missing recording must not be described as a broken movie.
        good=read(session)
        takes=versions[9]['edit']['film']['h3Recordings']
        assert len(takes)==3 and all(sha(t['path'])==t['sha256'] for t in takes)
        assert report['restored']['hash']==report['restored']['expected']
        failures=[(1,'damage','变动'),(2,'missing','无法读取'),(0,'invalid','格式无效'),
                  (0,'duration','超出'),(1,'suffix','路径无效')]
        for turn,(idx,tag,word) in enumerate(failures,3):
            data=read(session)
            focus=data['sessions'][0]
            focus['selectedVersionId']=versions[9]['id']
            focus['lastOutputPath']=versions[9]['outputPath']
            items=[dict(item) for item in takes]
            path=work/(tag+'.wav')
            assert not path.exists()
            if tag=='damage':
                shutil.copyfile(takes[0]['path'],path)
                assert sha(path)!=items[idx]['sha256']
            elif tag=='invalid':
                path.write_bytes(b'bad-wave')
                items[idx]['sha256']=sha(path)
            elif tag=='duration':
                with wave.open(str(path),'wb') as f:
                    f.setnchannels(1)
                    f.setframerate(16000)
                    f.setsampwidth(2)
                    f.writeframes(bytes(16000*2*11))
                items[idx]['sha256']=sha(path)
            elif tag=='suffix':
                path=path.with_suffix('.txt')
                shutil.copyfile(takes[idx]['path'],path)
            items[idx]['path']=str(path)
            focus['versions'][9]['edit']['film']['h3Recordings']=items
            run.put(session,data)
            client=launch(turn)
            preview(tag,'换回 H3 配音','只换配音')
            client.click('StartVideoButton')
            def stopped():
                assert not runtime.exists() and len(current()['versions'])==13
                msg=state(client,'VideoJobStatus')
                if any(t in msg for t in ('成片已保留','请先找回原片','未完成','找不到镜头','已保留原片')):
                    return msg
            msg=wait_until(client,stopped,seconds=60)
            report[tag]=msg
            save()
            assert word in msg and f'第 {idx+1} 句 H3 录音' in msg and '成片已保留' in msg,msg
            assert '恢复' in msg and '配音' in msg and '找回原片' not in msg,msg
            assert current()['selectedVersionId']==versions[9]['id']
            assert current()['versions']==focus['versions']
            assert current()['draftPrompt']==start['draftPrompt']
            assert sha(v['outputPath'])==v['outputSha256']
            if tag in ('damage','missing'):client.shot(proof/(tag+'.png'))
            preview(tag+'Alternate','换回系统配音','系统配音')
            normal_close(client)
            client=None
            assert not list(session.parent.rglob('voice-*.wav')) and not list(session.parent.rglob('film-pass-*.mp4'))
        assert all(sha(t['path'])==t['sha256'] for t in takes)
        assert current()['versions'][-1]==good['sessions'][0]['versions'][-1]
        assert sha(source/relative)==prior and all(sha(v['outputPath'])==v['outputSha256'] for v in versions)
        report.update(status='pass',submissions=0)
        print('verified',len(report['plays']),'versions, H3 identical',report['restored']['hash']==report['restored']['expected'],flush=True)
    except Exception as ex:
        report.update(status='failed',error=str(ex))
        if client and client.process:
            try:report['errorUI']=state(client,'VideoJobStatus')
            except Exception:pass
        raise
    finally:
        save()
        if client:client.stop()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for key in ('exe','user','work','out'):
        parser.add_argument('--'+key,type=Path,required=True)
    verify(parser.parse_args())
