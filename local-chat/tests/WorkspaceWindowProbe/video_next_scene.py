"""A real continuation must keep the displayed version and other draft. No inference is needed to prepare it."""
import argparse
from pathlib import Path
import run
from video_clip_edit import paper
from video_film_fixture import fixture,configure,events,paths,read
from video_versions_real import state
from video_studio import play,sha
from window_layout import normal_close
from footer_actions import wait_until


def verify(args):
    args.out.mkdir(parents=True,exist_ok=False)
    report={}
    with fixture(args) as root:
        store,rt=paths(root)
        c=run.Client(args.exe,root,False)
        def setup(home):
            paper(home,args.clips,args.comfy)
            configure(home)
            doc=run.get(store)
            s=doc['sessions'][0]
            s['versions'][0]['request']['origin']['editor']['text']='水彩画风，橙色纸船向右漂过石桥，固定机位，无配乐。'
            run.put(store,doc)
        def selected():
            d=read(store)
            return next((s for s in d.get('sessions',[]) if s['id']==d['activeId']),{})
        try:
            c.start(configure=setup)
            c.resize(1080,825)
            play(c)
            c.edit_video_draft()
            original=selected()
            draft=original['draftPrompt']
            assert draft=='暂存的日落镜头'
            c.set_value('VideoPromptInput','下一幕，小船靠岸')
            wait_until(c,lambda:c.req('video-plan')['primary']=='准备接拍')
            report['intent']=c.req('video-plan')
            c.click('StartVideoButton')
            wait_until(c,lambda:selected().get('draftContinuation') and '靠岸' in selected()['draftPrompt'],seconds=18)
            ready=selected()
            report['new']=ready['draftPrompt']
            assert all(x in ready['draftPrompt'] for x in ('水彩画风','固定机位','无配乐','小船靠岸'))
            assert '石桥' not in ready['draftPrompt']
            link=report['link']=ready['draftContinuation']
            assert link['frameIndex']==123 and sha(link['framePath'])==link['sha256'],link
            assert ready['draftSourceId']==original['selectedVersionId']==ready['selectedVersionId']
            assert ready['firstFramePath']==link['framePath']
            assert len(ready['versions'])==2 and not rt.exists() and not events(root)
            assert state(c,'VideoPromptInput')==ready['draftPrompt']
            normal_close(c)
            c=run.Client(args.exe,root,False)
            c.start(configure=configure,preserve_settings=True)
            play(c)
            c.edit_video_draft()
            assert state(c,'VideoPromptInput')==ready['draftPrompt'] and selected()['draftContinuation']==link
            c.click_clip_action('RestoreVideoDraftButton')
            wait_until(c,lambda:state(c,'VideoPromptInput')==draft)
            assert not selected().get('draftContinuation')
            assert all(v['outputSha256']==sha(v['outputPath']) for v in selected()['versions'])
            c.set_value('VideoPromptInput','保持刚才的风格，换成卡通画风，镜头推进，拍一只海鸥')
            wait_until(c,lambda:c.req('video-plan')['primary']=='准备接拍')
            c.click('StartVideoButton')
            wait_until(c,lambda:selected().get('draftContinuation') and '卡通' in selected()['draftPrompt'],seconds=20)
            override=report['override']=selected()['draftPrompt']
            assert '水彩' not in override and '固定机位' not in override and '无配乐' in override,override
            assert '镜头推进' in override and '海鸥' in override
            assert not rt.exists() and not events(root)
            normal_close(c)
            report['status']='pass'
            print(report['status'],report['new'],report['override'],link['frameIndex'],flush=True)
        finally:
            report['events']=events(root)
            run.put(args.out/'receipt.json',report)
            c.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for key in ('exe','comfy','out','video','clips'):p.add_argument('--'+key,type=Path,required=True)
    verify(p.parse_args())
