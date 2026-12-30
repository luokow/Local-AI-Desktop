"""Local-only WinUI review. A real image history copy is required. Never starts inference."""
import argparse
import json
from pathlib import Path
import shutil
import threading
import time
import traceback
import psutil
import win32gui
from image_continuous import Scenario, run, pressed, until, wait_for_workspace, sha
from window_layout import normal_close


class Polish(Scenario):
    def setup(self):
        self.report['mode'] = 'private desktop / saved images / no model'
        src = self.a.source
        self.data.mkdir(parents=True)
        for folder in ('generated-images','image-materials'):
            dest = self.data / folder
            dest.mkdir()
            for image in (src/folder).glob('*.png'):
                if image.is_file() and not image.is_symlink():
                    shutil.copyfile(image,dest/image.name)
        state = run.get(src/'image-sessions.json')
        self.ids = {i['id'][:6]: i['id'] for i in state['sessions']}
        state['activeId'] = self.ids[self.a.picture]
        state['inspirationId'] = self.ids[self.a.picture]
        if self.a.scene in ('home','light','room','radio','blank','hidden','narrow','outfit','scene','prefs','object'):
            state['activeId'] = ''
        if self.a.scene=='blank':
            self.before={}
            self.setup_ui()
            return
        run.put(self.history,state)
        self.before = state
        self.setup_ui()

    def setup_ui(self):
        self.c = c = run.Client(self.a.client,self.root,False)
        c.extra_env.update(LOCAL_AI_USER_ROOT=str(self.root/'test-user'),LOCAL_AI_IMAGE_FIXTURE='1')
        # No inference fixture and no invented completion. If a send is explicitly
        # tested, capture the serialized input, then terminate without a result.
        (self.root/'generate.py').write_text(
            "from pathlib import Path\nimport sys, shutil\np=Path(sys.argv[2]); assert sys.argv[1]=='--request'\n"
            "shutil.copyfile(p,Path(__file__).with_name('input.json'))\nsys.exit(17)\n", encoding='utf-8')
        def config(root):
            run.put(self.data/'reading-layout.json',dict(NavigationDock='top',InterfaceMotion=False,
                Workspaces=dict(RecentCount=0 if self.a.scene=='hidden' else 6),UiFontSize=14,InputFontSize=16))
            if self.a.scene=='prefs':
                run.put(self.data/'appearance.json',dict(PaletteId='orbit',ArtworkId='orbit',ShowArtwork=False))
            if self.a.scene in ('light','room'):
                run.put(self.data/'appearance.json',dict(PaletteId='folio', ArtworkId='orbit'))
        c.start(configure=config)
        pid = run.proc.GetProcessId(c.process)
        assert Path(psutil.Process(pid).exe()) == self.a.client
        self.pid = pid
        wait_for_workspace(c)
        c.resize(1110,780)
        self.record('window',pid=pid,desktop=c.dname,dpi=c.dpi)
        self.picture()

    def inspect_home(self):
        c=self.c
        self.snap('home')
        bounds=self.bounds()
        keys=['ImageInspiration','ImageContinueShortcut','BrowseRecentChats','SecondRecentChat',
              'ImagePrompt','ImageSubmit','ResumeRecentChat','RecentChatStrip','RecentImageThumbnail']
        self.record('home controls',bounds={k:bounds.get(k) for k in keys})
        assert 'ImageInspiration' not in bounds and not self.text('ImagePrompt')
        assert all(key in bounds for key in ('ImageContinueShortcut','RecentChatStrip','BrowseRecentChats'))
        c.resize(480,690)
        self.snap('narrow')
        c.resize(1110,780)
        self.settled('ImageContinueShortcut')
        pressed(c,'ImageContinueShortcut')
        until(lambda:len(self.active()['draftPlan']['materials'])==4)
        assert '红夹克' not in self.active()['draft'] and not (self.root/'input.json').exists()
        self.record('continue',draft=self.active()['draft'])
        selection=self.active()['draftPlan']
        c.resize(470,690)
        self.settled('ImagePickMore')
        pressed(c,'ImagePickMore')
        opened=[p['menuItemIds'] for p in c.req('open-tooltips')['popups']
                if p['isOpen'] and p['childType']=='MenuFlyoutPresenter']
        assert len(opened)==1 and opened[0].count('PickMenuImageMaterials')==1,opened
        c.click('PickMenuImageMaterials')
        until(lambda:'ArtInspect0' in c.req('interactive-rects')['bounds'])
        self.close('cancel')
        assert self.active()['draftPlan']==selection and not (self.root/'input.json').exists()
        self.record('compact materials cancelled')
        c.resize(1110,780)
        self.settled('ImageMaterials')
        pressed(c,'ImageMaterials')
        self.snap('materials',True)
        c.click('ArtInspect0')
        time.sleep(.5)
        self.snap('fitting',True)
        c.set_value('ArtMaterialDescription','左耳一枚小金环')
        self.pick('ArtTrialScope','once')
        self.close()
        self.close('cancel')
        assert not self.active()['draftPlan']['materials'][0].get('description')
        self.record('cancel trial')
        pressed(c,'ImageMaterials')
        c.click('ArtInspect0')
        time.sleep(.45)
        c.set_value('ArtMaterialDescription','左耳一枚小金环')
        self.pick('ArtTrialScope','once')
        self.close()
        self.close()
        selected=self.active()['draftPlan']
        assert selected['materials'][0]['description']=='左耳一枚小金环'
        assert not selected['following'][0].get('description')
        self.record('trial only',plan=selected)
        pressed(c,'ImageMaterials')
        self.toggle('ArtUse0')
        assert not c.req('check','ArtUse1')['isChecked']
        self.close()
        assert len(self.active()['draftPlan']['materials'])==2
        self.record('deselected dependents')
        self.stop()
        self.setup_ui()
        c=self.c
        pressed(c,'ImageMaterials')
        c.click('ArtRestoreMaterials')
        time.sleep(.48)
        self.close()
        assert self.active()['draftPlan']['materials']==selected['materials']
        self.record('restored after reopen')
        pressed(c,'ImageMaterials')
        self.toggle('ArtUse0')
        self.close()
        hand='人物 · 手写保留\n灯塔亮了。'
        c.set_value('ImagePrompt',hand)
        actual=self.text('ImagePrompt')
        assert actual.splitlines()==hand.splitlines()
        pressed(c,'ImageSubmit')
        until(lambda:(self.root/'input.json').exists() and self.active()['state']=='Failed')
        received=run.get(self.root/'input.json')
        assert received['prompt'].endswith(actual) and self.active()['draft']==actual
        assert all(x not in received['prompt'] for x in ['红夹克','小金环','黑色短发'])
        assert '棕色短靴' in received['prompt']
        assert received['conditioning']['references']==[selected['materials'][2]['sha256']]
        self.record('receiver inspected input, intentional nonzero exit',prompt=received['prompt'])

    def inspect_alternate(self):
        c=self.c
        scene=self.a.scene
        assert not self.text('ImagePrompt')
        if scene=='scene':
            pressed(c,'ImageHomeMore')
            c.click('ArtHomeScene')
            until(lambda:bool(self.state()['activeId']))
            assert self.active()['draft'] and not self.active()['draftPlan']['materials'] and not self.active()['draftPlan'].get('canvas')
            self.snap('no-picture')
        elif scene=='prefs':
            assert not {'ImageStoryIdea','ImageContinueShortcut'} & self.bounds().keys()
            self.snap('no-art')
            pressed(c,'ImageHomeMore')
            c.click('ArtHomeAngle')
            until(lambda:bool(self.state()['activeId']))
            until(lambda:self.active()['draftPlan'].get('canvas'))
            assert self.active()['draftPlan']['canvas']['id']==self.ids[self.a.picture]
        elif scene=='narrow':
            # The element rect includes the part clipped by the Grid column.
            # Check both sides of the actual icon, not just its UIA presence.
            for width in (460,480,515,420):
                c.resize(width,675)
                bounds=self.bounds()
                for key in ('ImageParameters','ImageGuide','ImageMaterials','ExpandImagePrompt','ImageHomeMore'):
                    r=bounds[key]
                    for x in (r['x']+4,r['x']+r['w']/2,r['x']+r['w']-4):
                        hit=c.req('hit-test-point',key,f"{x:.3f},{r['y']+r['h']/2:.3f}")
                        assert hit['ownsFirst'],(width,key,x,hit)
                self.record('image tools hit on both sides',width=width,back='ImageBack' in bounds)
            c.resize(420,700)
            self.snap('narrow')
            self.settled('ImageHomeMore')
            pressed(c,'ImageHomeMore')
            c.click('ArtHomeAngle')
            until(lambda:'回望渔港' in self.active()['draft'])
            assert self.active()['draftPlan']['canvas']['id']==self.ids[self.a.picture]
        elif scene in ('blank','hidden'):
            self.snap(scene)
            assert not {'RecentImageThumbnail','ImageContinueShortcut','RecentChatStrip'} & self.bounds().keys()
            if scene=='blank':
                pressed(c,'ImageViewIdea')
                until(lambda:len(self.active()['draftPlan']['materials'])==4)
            else:
                c.set_value('ImagePrompt','独立手写，保留我自己的选择')
                assert self.text('ImagePrompt')=='独立手写，保留我自己的选择'
                pressed(c,'ImageMaterials')
                self.close('cancel')
                until(lambda:bool(self.state()['activeId']))
                until(lambda:self.active()['draft']=='独立手写，保留我自己的选择')
                assert not self.active()['draftPlan']['materials'] and 'ImageInspiration' not in self.bounds()
        else:
            self.snap(scene)
            pressed(c,'ImageContinueShortcut')
            term='第一场雪' if scene=='room' else '橱窗'
            until(lambda:term in self.active()['draft'])
            assert '旅人' not in self.active()['draft'] and self.active()['draftPlan']['canvas']['id']==self.ids[self.a.picture]
        assert not (self.root/'input.json').exists()
        self.record('editable idea',scene=scene,text=self.active()['draft'],plan=self.active()['draftPlan'])

    def inspect_board(self):
        c=self.c
        old=self.active()
        order=self.state()['frameOrder']
        self.show('ImageSequence')
        time.sleep(.55)
        self.snap('board',True)
        c.click('ArtLater0')
        time.sleep(.25)
        self.snap('moved',True)
        self.close('cancel')
        assert self.state()['frameOrder']==order
        self.show('ImageSequence')
        time.sleep(.5)
        c.click('ArtFaces')
        time.sleep(.6)
        self.snap('people',True)
        self.close('cancel')
        time.sleep(.55)
        c.click('ArtExport')
        time.sleep(.55)
        self.snap('export',True)
        self.pick('ImageBoardExportKind','video')
        self.toggle('ArtExportPick0')
        self.toggle('ArtExportPick1')
        assert not c.req('dialog-primary-enabled')['enabled']
        self.toggle('ArtExportPick1')
        assert c.req('dialog-primary-enabled')['enabled']
        self.close('cancel')
        time.sleep(.45)
        c.click('ArtLater0')
        time.sleep(.25)
        self.close()
        after=[order[1],order[0],*order[2:]]
        assert self.state()['frameOrder']==after
        self.record('cancel, compare, subset, single move',order=after)
        self.show('ImageSequence')
        time.sleep(.6)
        c.click('ArtVersion0_1')
        until(lambda:self.active()['id']==self.ids['7c5d7a'])
        time.sleep(.4)
        self.show('ImageSequence')
        time.sleep(.55)
        c.click('ArtBranch')
        until(lambda:self.active()['state']=='Draft' and self.active().get('parentId')==self.ids['7c5d7a'])
        assert self.active()['seriesId']!=self.ids['f0494c'] and self.state()['frameOrder']==after
        assert old['draft']==next(s['draft'] for s in self.state()['sessions'] if s['id']==old['id'])
        self.record('branch from alternative',id=self.active()['id'])
        self.stop()
        self.setup_ui()
        assert self.state()['frameOrder']==after and self.active()['parentId']==self.ids['7c5d7a']
        self.record('reopened branch')

    def inspect_export(self):
        import base64
        import io
        import re
        import zipfile
        from PIL import Image
        c=self.c
        order=self.state()['frameOrder']
        old=self.active()
        self.show('ImageSequence')
        time.sleep(.6)
        before=self.state()['choice'][old['frameId']]
        assert before!=old['id']
        c.click('ArtAdopt')
        until(lambda:self.state()['choice'][old['frameId']]==old['id'])
        time.sleep(.4)
        self.show('ImageSequence')
        time.sleep(.6)
        c.click('ArtUndoChoice')
        until(lambda:self.active()['id']==before)
        time.sleep(.4)
        self.record('version adopted, undo restored',version=before)
        self.show('ImageSequence')
        time.sleep(.55)
        c.click('ArtLater0')
        time.sleep(.25)
        for kind in ('video','album','storyboard'):
            ext='.zip' if kind=='video' else '.html'
            dest=run.check_save_destination(self.out/('selection-'+kind+ext))
            c.click('ArtExport')
            time.sleep(.55)
            self.pick('ImageBoardExportKind',kind)
            if kind=='album':
                self.toggle('ArtExportPick1')
            self.close()
            assert run.drive_native_file_picker(c,dest,saving=True)=='selected'
            until(lambda:dest.is_file() and dest.stat().st_size>64,10)
            time.sleep(.65)
            if kind=='video':
                with zipfile.ZipFile(dest) as files:
                    assert files.namelist()==['frame-001.png','frame-002.png']
                    encoded=[files.read(n) for n in files.namelist()]
            else:
                page=dest.read_text('utf-8')
                assert '红夹克' not in page and '领跑' not in page and '原画' not in page
                assert ('<main class=board>' in page)==(kind=='storyboard')
                encoded=[base64.b64decode(x) for x in re.findall('data:image/png;base64,([^"]+)',page)]
            pictures=[before,order[0]][:1 if kind=='album' else 2]
            assert len(encoded)==len(pictures)
            for data,source in zip(encoded,pictures):
                with Image.open(io.BytesIO(data)) as image, Image.open(self.data/'generated-images'/(source+'.png')) as origin:
                    assert not set(image.info).intersection(['dgl','prompt','exif','parameters','workflow'])
                    assert origin.size==image.size and origin.convert('RGBA').tobytes()==image.convert('RGBA').tobytes()
            self.record('pixel-identical export',kind=kind,path=dest.name,pictures=pictures,bytes=dest.stat().st_size)
        self.close('cancel')
        assert self.state()['frameOrder']==order
        self.show('ImageSequence')
        time.sleep(.55)
        c.click('ArtInsert')
        until(lambda:self.active()['state']=='Draft')
        inserted=self.active()['id']
        assert self.state()['frameOrder']==order[:2]+[inserted]+order[2:]
        assert next(s for s in self.state()['sessions'] if s['id']==old['id'])['draft']==old['draft']
        self.record('insert without overwriting draft',order=self.state()['frameOrder'])

    def inspect_trial(self):
        c=self.c
        pressed(c,'ImageContinueShortcut')
        until(lambda:bool(self.state()['activeId']))
        until(lambda:self.active()['draftPlan']['materials'])
        initial=self.active()['draftPlan']['materials']
        original=self.active()['draft']
        old_library=self.state()['library']
        if self.a.scene=='object':
            assert initial[0]['kind']=='Object'
            pressed(c,'ImageMaterials')
            c.click('ArtInspect0')
            time.sleep(.4)
            self.pick('ArtTrialScope','save')
            c.set_value('ArtTrialName','黄铜旋钮收音机')
            c.set_value('ArtMaterialDescription','两个黄铜旋钮')
            self.snap('object',True)
            self.close()
            self.close()
            stored=self.state()
            assert len(stored['library'])==len(old_library)+1
            copy=stored['library'][-1]
            assert copy['description']=='两个黄铜旋钮' and copy['name']=='黄铜旋钮收音机' and copy['id']!=initial[0]['id']
            assert self.active()['draftPlan']['following']==initial and self.active()['draftPlan']['materials']==[copy]
            self.stop()
            self.setup_ui()
            assert self.state()['library'][-1]==copy and self.active()['draftPlan']['materials']==[copy]
            self.record('object copy preserved with original and independent following')
            return
        assert len(initial)==4
        pressed(c,'ImageMaterials')
        c.click('ArtInspect0')
        time.sleep(.45)
        self.toggle('ArtReplaceLook')
        self.pick('ArtTrialScope','next')
        c.set_value('ArtNewLook','黄色雨衣、深蓝长裤和白色球鞋')
        self.snap('wardrobe',True)
        self.close()
        self.close()
        plan=self.active()['draftPlan']
        rain=next(m for m in plan['materials'] if '雨衣' in m['name'])
        assert not plan.get('following') and rain['personId']==initial[0]['id'] and not rain['sha256']
        assert not any('红夹克' in m['name'] for m in plan['materials']) and self.active()['draft']==original
        assert self.state()['library']==old_library
        self.record('text outfit instead of old reference',materials=plan['materials'])
        self.stop()
        self.setup_ui()
        c=self.c
        assert self.active()['draftPlan']==plan
        pressed(c,'ImageSubmit')
        until(lambda:(self.root/'input.json').exists() and self.active()['state']=='Failed')
        request=run.get(self.root/'input.json')
        text=request['prompt']
        assert request['conditioning']['references']==[initial[0]['sha256'],initial[2]['sha256']]
        assert '红夹克' not in text and '黑色短发的造型「黄色雨衣' in text and '青色长风衣和棕色短靴' in text and text.endswith(original)
        self.record('receiver inspected replacement and companion',prompt=text)

    def inspect_work(self):
        c=self.c
        old=self.active()
        if self.a.scene=='proof':
            pressed(c,'ImageActions')
            c.click('ImageEditProof')
            time.sleep(.85)
            self.snap('focus',True)
            report=self.text('ArtCounters')
            expected=old['result']['conditioning']
            assert f"{expected['changed']:,}" in report and f"{expected['protected']:,}" in report and '不一致' not in report
            assert c.req('check','ArtProofFocus')['isChecked']
            c.set_value('ArtProofSlider','24')
            assert self.text('ArtProofSlider')=='24'
            self.snap('split',True)
            self.toggle('ArtProofFocus')
            time.sleep(.2)
            for choice in ('original','raw','mask',old['plan'].get('focusId'),'final'):
                if choice is None:continue
                self.pick('ArtProofSource',choice)
                time.sleep(.32)
                status=self.text('ArtProofStatus')
                assert '无法' not in status
                if choice in ('raw','mask','final'): c.set_value('ArtProofSlider','100')
                self.snap('proof-'+choice[:6],True)
                self.record('verified source',choice=choice,status=status,counters=report)
            self.close('cancel')
            assert self.active()['draft']==old['draft']
            return
        pressed(c,'ImageGuide')
        c.click('ImageCurrentReference')
        time.sleep(.52)
        if not c.req('check','ImageUseColors')['isChecked']:self.toggle('ImageUseColors')
        assert '#' in self.text('ImageGuidePreview')
        self.snap('palette',True)
        self.close('cancel')
        assert self.active()['draft']==old['draft']
        self.record('color sampling cancellation')
        self.show('ImageRepair')
        time.sleep(.44)
        self.snap('repair',True)
        assert c.req('selected','RepairReference')['id']=='canvas'
        c.req('expand','ArtPrecision')
        time.sleep(.25)
        def put(text):
            c.set_value('ArtSelectionCoordinates',text)
            c.click('ArtSelectionAdd')
        put('895,767,2,2')
        assert '重新' in self.text('ArtSelectionSummary')
        self.toggle('ArtSelectionMarker')
        put('665,300')
        self.snap('marker',True)
        assert '选入 1' in self.text('ArtSelectionSummary')
        self.toggle('ArtSelectionBrush')
        c.set_value('ArtBrushSize','38')
        put('648,312')
        self.toggle('ArtSelectionSubtract')
        c.set_value('ArtBrushSize','20')
        put('648,312')
        self.toggle('ArtSelectionSubtract')
        c.set_value('ArtBrushSize','6')
        put('648,312')
        assert '选入 3' in self.text('ArtSelectionSummary') and '扣除 1' in self.text('ArtSelectionSummary')
        self.snap('refill',True)
        c.click('ArtSelectionUndo')
        assert '选入 2' in self.text('ArtSelectionSummary')
        put('648,312')
        c.click('ArtResetZoom')
        c.set_value('RepairFeather','6')
        c.req('expand','RepairReferenceThumbs')
        time.sleep(.25)
        c.click('RepairThumb1')
        target=old['plan']['materials'][1]
        assert c.req('selected','RepairReference')['id']==target['id']
        c.set_value('RepairPrompt','只调整短发旅人的衣袖，手写不能被清掉。')
        self.close()
        draft=self.active()
        plan=draft['draftPlan']
        area=plan['area']
        assert [s['subtract'] for s in area['strokes']]==[False,False,True,False]
        pixel_edges=[s.get('pixelEdges',False) for s in area['strokes']]
        assert pixel_edges==[True,False,False,False]
        assert len(area['polygons'][0])>4 and round(area['feather']*768)==6 and plan['focusId']==target['id']
        self.record('ordered strokes',numPoints=[len(s['polygon']) for s in area['strokes']],pixelEdges=pixel_edges,focus=plan['focusId'])
        self.stop()
        self.setup_ui()
        c=self.c
        assert self.active()['draftPlan']==plan
        c.click('ImagePick0')
        time.sleep(.54)
        assert self.text('RepairFeather')=='6'
        assert c.req('selected','RepairReference')['id']==target['id']
        c.click('ArtSelectionReset')
        self.close('cancel')
        assert self.active()['draftPlan']==plan
        self.record('reopen and cancel')
        pressed(c,'ImageSubmit')
        until(lambda:(self.root/'input.json').exists() and self.active()['state']=='Failed')
        request=run.get(self.root/'input.json')
        sent=request['conditioning']
        assert sent['sourceId']==old['id'] and sent['area']==area
        assert sent['references']==[old['result']['sha256'],target['sha256']]
        assert '青色长风衣' not in request['prompt'] and request['prompt'].endswith(draft['draft'])
        self.record('received brush and wardrobe request',references=sent['references'])

    def audit(self):
        self.setup()
        if self.a.scene in ('home','light'):
            self.inspect_home()
        elif self.a.scene=='export':
            self.inspect_export()
        elif self.a.scene=='board':
            self.inspect_board()
        elif self.a.scene in ('object','outfit'):
            self.inspect_trial()
        elif self.a.scene in ('room','radio','blank','hidden','narrow','scene','prefs'):
            self.inspect_alternate()
        else:
            self.inspect_work()


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--client',required=True,type=Path)
    p.add_argument('--source',required=True,type=Path,help='story06/local-chat/data')
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--scene',choices=['home','light','work','board','export','proof','room','radio','blank','hidden','narrow','scene','prefs','outfit','object'],required=True)
    p.add_argument('--picture',default='5ad622')
    args=p.parse_args()
    args.client=args.client.resolve(strict=True)
    args.out=args.out.resolve()
    args.out.mkdir(parents=True,exist_ok=False)
    scenario=Polish(args,args.out/'private')
    seen=set()
    stopped=threading.Event()
    def observe():
        while not stopped.wait(.04):
            foreground=win32gui.GetForegroundWindow()
            if foreground: seen.add(run.proc.GetWindowThreadProcessId(foreground)[1])
    observer=threading.Thread(target=observe,daemon=True)
    observer.start()
    try:
        scenario.audit()
        scenario.stop()
        tested=[x['pid'] for x in scenario.records if x['step']=='window']
        assert tested and set(tested).isdisjoint(seen)
        assert all(not psutil.pid_exists(pid) for pid in tested)
        scenario.record('closed',testPids=tested,foregroundHits=len(set(tested)&seen))
        scenario.report['status']='PASS'
    except Exception:
        scenario.report['problem']=traceback.format_exc()
        raise
    finally:
        if scenario.c is not None: scenario.c.stop()
        stopped.set()
        observer.join(1)
        scenario.save()

if __name__=='__main__':
    main()
