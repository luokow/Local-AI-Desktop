"""Switch between two identically named sessions while a local fixture holds a real pending job."""
import argparse
from pathlib import Path
from datetime import datetime,timezone
import shutil
import run
from video_film_fixture import configure, events, fixture, paths, read
from video_runtime_reconnect import job
from footer_actions import wait_until
from window_layout import normal_close

def check(args):
    args.out.mkdir(parents=True,exist_ok=False)
    with fixture(args) as root:
        store,rt=paths(root)
        c=run.Client(args.exe,root,False,history=True)
        first,other='video-history','video-same-title'
        shutil.copyfile(args.video,root/'stub/output/existing.mp4')
        (root/'wait-lookup').touch()
        def prepare(home):
            configure(home,'video')
            data=run.get(store)
            data['activeId']=first
            for item in data['sessions']:
                if item['id'] in (first,other): item['title']='同名视频'
            run.put(store,data)
            run.put(rt,dict(schema_version=1,running=dict(job=job(first,'first existing task'),
                prompt_id='existing',profile_id='minimax-h3',started_at_utc=datetime.now(timezone.utc).isoformat(),elapsed_seconds=1),
                queue=[]))
        button="ReturnRunningButton"
        def current():return c.req("selected","VideoSessionPicker")["id"]
        def visible():return button in c.req("interactive-rects")["bounds"]
        try:
            c.start(configure=prepare)
            c.resize(958,760)
            wait_until(c,lambda:events(root)==['lookup existing'],seconds=18)
            assert current()==first and not visible()
            c.select('VideoSessionPicker',other)
            wait_until(c,lambda:current()==other and visible())
            draft='窗边的书架只保留为草稿'
            c.set_value('VideoPromptInput',draft)
            run.wait_value(c,'VideoPromptInput',draft)
            c.shot(args.out/'video-return.png')
            c.click(button)
            wait_until(c,lambda:current()==first and not visible())
            assert read(rt)['running']['job']['SessionId']==first
            (root/'wait-lookup').unlink()
            wait_until(c,lambda:not rt.exists(),seconds=25)
            c.select('VideoSessionPicker',other)
            run.wait_value(c,'VideoPromptInput',draft)
            assert not visible()
            saved={s['id']:s for s in read(store)['sessions']}
            assert saved[other]['draftPrompt']==draft and not saved[other].get('versions')
            assert [v.get('promptId') for v in saved[first]['versions']]==['existing']
            assert not [e for e in events(root) if e.startswith('submit')]
            normal_close(c)
            run.put(args.out/'receipt.json',dict(status='PASS',events=events(root),returned=first,draft=draft,
                other=other,uiHash=run.sha(args.exe)['QwenLocalChat.WinUI.dll']))
        except Exception:
            try:c.shot(args.out/'error.png')
            except Exception:pass
            raise
        finally:
            c.stop()

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for key in ('exe','out','video','comfy'):p.add_argument('--'+key,type=Path,required=True)
    check(p.parse_args())
