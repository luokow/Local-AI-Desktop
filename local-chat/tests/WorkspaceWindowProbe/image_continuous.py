"""Private WinUI acceptance. The fixture replays known pixels, never evidence of inference."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import traceback
import win32gui
import psutil
from image_generation import FIXTURE, pressed, run, until, wait_for_workspace
from window_layout import normal_close

REPLAY = FIXTURE.replace("assert set(payload) ==", "assert set(payload)-{'conditioning'} ==").replace(
    "if mode != 'missing':", """proof={}
if 'conditioning' in payload:
    def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
    inp=payload['conditioning']
    refs=inp['references']
    verified=[]
    for i,h in enumerate(refs):
        path = (output.parent/(inp['sourceId']+'.png') if i==0 and inp.get('sourceId') else
                output.parent.parent/'image-materials'/(h+'.png'))
        assert sha(path)==h
        verified.append(h)
    proof=dict(references=verified,visionSha256='a'*64,requestSha256=sha(request))
    if mode=='wrong-order':
        proof['references']=list(reversed(verified))
    if inp.get('area'):
        raw=output.with_suffix('.raw.png')
        mask=output.with_suffix('.mask.png')
        shutil.copyfile(base/'raw.png',raw)
        shutil.copyfile(base/'mask.png',mask)
        metrics=json.loads((base/'comparison.json').read_bytes())
        assert sha(mask)==metrics['mask_sha256'] and sha(raw)==metrics['files']['model']
        assert refs[0]==metrics['files']['base'] and sha(base/'repair.png')==metrics['files']['final']
        proof.update(rawSha256=sha(raw),maskSha256=sha(mask),protected=metrics['final']['outside']['total'],
            changed=metrics['final']['inside']['changed_RGBA'],rawOutside=metrics['model']['outside']['changed_RGBA'],
            outsideChanged=metrics['final']['outside']['changed_RGBA'])
if mode.startswith('hold'):
    import time
    for _ in range(150):
        if (base/'resume').exists(): break
        time.sleep(.1)
    else: sys.exit(4)
if mode != 'missing':""").replace("base/'sample.png'","base/(mode+'.png')").replace(
    "emit('done',output", """if proof: extra.update(conditioning=proof,sha256=sha(output))
emit('done',output""")

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

class Scenario:
    def __init__(self, args, root):
        self.a=args
        self.out=args.out
        self.root=root
        self.data=root/'local-chat/data'
        self.originals=self.data/'generated-images'
        self.history=self.data/'image-sessions.json'
        self.records=[]
        self.report={'client':str(args.client),'exeHash':sha(args.client),
                     'assemblyHash':sha(args.client.with_suffix('.dll')),'steps':self.records,
                     'scene':args.scene,'mode':'protocol replay','status':'FAIL'}
        self.c = None
        self.foreground=win32gui.GetForegroundWindow()
        self.save()
    def save(self):
        run.put(self.out/'receipt.json',self.report)
    def record(self,name,**details):
        print(name,flush=True)
        self.records.append(dict(step=name,**details))
        self.save()
    def start(self,setup=None, *, top=False,pin=False,english=False):
        self.c=c=run.Client(self.a.client,self.root,False)
        c.extra_env.update(LOCAL_AI_USER_ROOT=str(self.root/'test-user'),LOCAL_AI_IMAGE_FIXTURE='1')
        (self.root/'generate.py').write_text(REPLAY,encoding='utf-8')
        def configure(root):
            if setup: setup(root)
            if top or pin or english:
                run.put(self.data/'reading-layout.json',dict(NavigationDock='top' if top else 'left',
                    UiFontSize=22 if english else 14,InputFontSize=20 if english else 16,
                    InterfaceMotion=False,PinHistory=pin,Workspaces=dict(RecentCount=3)))
            if english:(self.data/'ui-language.txt').write_text('en-US',encoding='utf-8')
        c.start(configure=configure)
        pid=run.proc.GetProcessId(c.process)
        assert Path(psutil.Process(pid).exe())==self.a.client
        wait_for_workspace(c)
        c.resize(1110,780)
        self.record('private window',desktop=c.dname,pid=pid,dpi=c.dpi)
    def stop(self):
        if self.c is None:return
        c,self.c=self.c,None
        try: normal_close(c)
        finally: c.stop()
    def state(self):
        return run.get(self.history)
    def active(self):
        obj=self.state()
        return next(s for s in obj['sessions'] if s['id']==obj['activeId'])
    def jobs(self):
        log=self.root/'received.jsonl'
        return [json.loads(x) for x in log.read_text(encoding='utf-8').splitlines()] if log.exists() else []
    def text(self,id):
        return self.c.req('value',id)['value']
    def bounds(self):
        return self.c.req('rects')['bounds']
    def pick(self,id,key):
        self.c.req('select',id,str(key))
        assert self.c.req('selected',id)['id']==str(key)
    def snap(self,name,dialog=False):
        time.sleep(.22)
        self.c.req('capture-dialog' if dialog else 'capture')
        shutil.copyfile(self.root/'frame.png',self.out/(name+'.png'))
    def close(self,action='primary'):
        if action=='primary': assert self.c.req('dialog-primary-enabled')['enabled']
        reply=self.c.req('dialog-choice',action)
        if action=='primary': assert reply['result']=='Primary',reply
        time.sleep(.42)
    def picture(self):
        pressed(self.c,'ImageDockButton')
        until(lambda:'ImagePrompt' in self.bounds())
        time.sleep(.3)
    def select(self,id):
        self.c.select('ImageHistory',id)
        until(lambda:self.active()['id']==id)
        time.sleep(.36)
    def settled(self,key):
        old=None
        def ready():
            nonlocal old
            rect=self.bounds().get(key)
            if not rect or rect!=old:
                old=rect
                return False
            point=f"{rect['x']+rect['w']/2},{rect['y']+rect['h']/2}"
            return self.c.req('hit-test-point',key,point)['ownsFirst']
        until(ready,5)
    def show(self,id):
        if id in self.bounds():pressed(self.c,id)
        else:
            pressed(self.c,'ImageActions')
            self.c.click('Compact'+id)
            time.sleep(.4)
        if id in ('ImageRevise','ImageContinue'):
            self.settled('ImageMaterials')
    def home(self):
        self.start()
        self.picture()
        c=self.c
        self.snap('first')
        self.record('blank',visible=list(k for k in self.bounds() if k.startswith('Image')))
        assert 'ImageStoryIdea' in self.bounds()
        self.record('focus',value=c.req('focused'))
        assert c.req('focused')['id']=='ImagePrompt'
        pressed(c,'ImageViewIdea')
        until(lambda:self.history.exists() and len(self.active()['draftPlan']['materials'])==4)
        assert not self.jobs()
        self.snap('idea')
        view=self.bounds()
        assert 'ImagePick2' not in view
        for key in ['ImageCamera','ImagePick0','ImagePick1','ImageReceiptPreview']:
            rect=view[key]
            point=f"{rect['x']+rect['w']/2},{rect['y']+rect['h']/2}"
            assert c.req('hit-test-point',key,point)['ownsFirst'],key
        c.resize(470,690)
        self.snap('ideas-narrow')
        pressed(c,'ImagePickMore')
        c.click('PickMenuImageMaterials')
        time.sleep(.44)
        self.close('cancel')
        c.resize(1110,780)
        pressed(c,'ImageReceiptPreview')
        self.snap('input',True)
        self.close('cancel')
        pressed(c,'ImageMaterials')
        self.snap('materials',True)
        c.click('ArtCamera')
        time.sleep(.47)
        self.snap('camera',True)
        c.click('ArtSwap')
        self.close()
        self.close()
        assert self.active()['draftPlan']['direction']['positions'][0]['place']=='右侧'
        self.record('story ready',plan=self.active()['draftPlan'])
        assert not self.jobs()

    def toggle(self,id):
        self.c.req('check',id,'toggle')
    def settings(self,seed=486209):
        self.c.click('ImageParameters')
        time.sleep(.36)
        for k,v in (('ImageWidth',896),('ImageHeight',768),('ImageSeed',seed)):
            self.c.set_value(k,str(v))
        if self.c.req('check','ImageRandom')['isChecked']: self.toggle('ImageRandom')
        self.close()
    def boot(self):
        story=self.a.story
        for output,path in [('platform','01-platform/image'),('harbor','02-harbor/image'),
                ('mask','local-fix/boots/mask'),('raw','local-fix/boots/image'),('repair','local-fix/boots/result')]:
            shutil.copyfile(story/(path+'.png'),self.root/(output+'.png'))
        shutil.copyfile(story/'local-fix/boots/comparison.json',self.root/'comparison.json')
        self.regions=run.get(story/'local-fix/boots/request.json')['regions']
    def send(self,mode,expect='Completed'):
        (self.root/'mode.txt').write_text(mode)
        n=len(self.jobs())
        pressed(self.c,'ImageSubmit')
        until(lambda: len(self.jobs())==n+1 and self.active()['state'] not in ('Draft','Running'),12)
        task=self.active()
        assert task['state']==expect,(task['state'],task.get('error'))
        if expect=='Completed':
            until(lambda:'ImageOpen' in self.bounds())
            time.sleep(.42)
        self.record('replay '+mode,id=task['id'],state=task['state'],frame=task.get('frameId'),series=task.get('seriesId'))
        return task
    def source(self):
        from chat_continuity import session
        from product_transfer import configure
        line='站台的长椅上，一人捏着信纸的一角，两人低头读信。'
        def setup(root):
            chats,_,_=configure(root)
            chats[0]=session('A',['给这两位旅伴画一幕。','前文不要。'+line+'后文不要。'],draftInput='聊天中的未发草稿')
            run.put(self.data/'sessions.json',dict(version=1,activeId='A',sessions=chats))
        self.start(setup,top=True)
        self.picture()
        c=self.c
        pressed(c,'ImageViewIdea')
        until(lambda:self.history.exists() and len(self.active()['draftPlan']['materials'])==4)
        pressed(c,'ImageMaterials')
        self.toggle('ArtSavePicks')
        self.close()
        assert len(self.state()['library'])==4 and not self.jobs()
        c.set_value('ImagePrompt','另一幅没发出的原稿')
        pressed(c,'ChatModeItem')
        until(lambda:c.req('selected','SessionPicker')['id']=='A')
        assert c.req('select-rich-range','',line)['selected']==line
        until(lambda:'SendSelectedTextToImage' in c.req('interactive-rects')['bounds'])
        self.snap('passage')
        c.click('SendSelectedTextToImage')
        until(lambda:self.active()['draft']==line and self.text('ImagePrompt')==line)
        assert self.active()['chatSource']['excerpt']==line and not self.active()['draftPlan']['materials']
        pressed(c,'ImageMaterials')
        for i in range(4):self.toggle('ArtUse'+str(i))
        c.click('ArtCamera')
        time.sleep(.55)
        self.pick('ArtIntent','read')
        self.close()
        self.close()
        self.settings(486208)
        assert len(self.active()['draftPlan']['materials'])==4 and not self.jobs()
        self.record('selection',id=self.active()['id'],excerpt=line,plan=self.active()['draftPlan'])
    def area(self,task):
        c=self.c
        self.show('ImageRepair')
        self.snap('area-before',True)
        c.req('expand','ArtPrecision')
        time.sleep(.32)
        for pts in self.regions:
            c.set_value('ArtSelectionCoordinates',' '.join('%d,%d'%tuple(p) for p in pts))
            c.click('ArtSelectionAdd')
        self.snap('area',True)
        wearer=task['plan']['materials'][3]['id']
        self.pick('RepairReference',wearer)
        c.set_value('RepairPrompt','左边领跑的高马尾女孩换回定妆图里的棕色短靴，小腿露出。保留奔跑姿势。')
        self.close()
        plan=self.active()['draftPlan']
        assert plan['focusId']==wearer and len(plan['area']['polygons'])==2
        self.record('two regions',source=task['id'],wearer=wearer)
    def flow(self):
        self.boot()
        self.source()
        c=self.c
        first=self.send('platform')
        self.snap('platform')
        self.show('ImageContinue')
        until(lambda:self.active()['state']=='Draft')
        c.set_value('ImagePrompt','午后渔港，两人互换左右跑向码头。马尾在左。')
        assert self.active()['draftPlan']['materials']==first['plan']['materials']
        assert self.active()['draftPlan']['canvas'] is None
        quay=self.send('harbor')
        self.snap('harbor')
        assert quay['seriesId']==first['seriesId'] and quay['frameId']!=first['frameId']
        c.set_value('ImagePrompt','第二张也有还没发的提示词')
        self.show('ImageContinue')
        c.set_value('ImagePrompt','甲板上未提交的下一稿')
        parked=self.active()['id']
        self.select(quay['id'])
        self.area(quay)
        edit=self.send('repair')
        self.snap('repair')
        assert edit['frameId']==quay['frameId']
        assert self.jobs()[-1]['conditioning']['references']==[quay['result']['sha256'],quay['plan']['materials'][3]['sha256']]
        pressed(c,'ImageActions')
        c.click('ImageEditProof')
        self.snap('proof',True)
        self.close('cancel')
        self.show('ImageSequence')
        self.snap('series',True)
        c.click('ArtAdopt')
        until(lambda:self.state()['choice'].get(quay['frameId'])==edit['id'])
        time.sleep(.42)
        self.show('ImageContinue')
        child=self.active()
        assert child['draftPlan']['materials']==quay['plan']['materials'] and child['draftPlan']['canvas'] is None
        assert child['parentId']==edit['id'] and child['draftPlan']['area'] is None
        c.set_value('ImagePrompt','从修正版接着画')
        self.select(edit['id'])
        self.show('ImageBorrow')
        self.toggle('ArtUse2')
        self.close()
        borrowed=self.active()
        assert borrowed['seriesId']!=edit['seriesId'] and borrowed['chatSource'] is None
        assert borrowed['draftPlan']['materials']==[quay['plan']['materials'][2]]
        assert borrowed['draft']=='' and borrowed['draftPlan']['canvas'] is None
        self.snap('borrowed')
        self.select(edit['id'])
        self.show('ImageSequence')
        c.click('ArtInsert')
        until(lambda:self.active()['state']=='Draft')
        inserted=self.active()['id']
        assert self.state()['frameOrder'][2]==inserted
        self.select(edit['id'])
        self.show('ImageSequence')
        c.click('ArtLater2')
        self.close()
        assert self.state()['frameOrder'][3]==inserted
        self.select(edit['id'])
        self.record('selected, continued, borrowed and reordered',edited=edit['id'],parked=parked,child=child['id'],inserted=inserted)
        pressed(c,'ImageActions')
        c.click('ImagePinIdea')
        until(lambda:self.state()['inspirationId']==edit['id'])
        pressed(c,'NewSessionButton')
        until(lambda:self.active()['state']=='Draft')
        self.snap('recent')
        assert not self.active()['draft'] and not self.active()['draftPlan']['materials'] and not self.active()['draftPlan']['canvas']
        assert 'ResumeRecentChat' in self.bounds()
        pressed(c,'ImageHomeMore')
        c.click('ArtHomeAngle')
        until(lambda:self.active()['draftPlan']['canvas'])
        assert self.active()['draftPlan']['canvas']['id']==edit['id']
        self.select(edit['id'])
        self.stop()
        self.start(top=True)
        self.picture()
        c=self.c
        until(lambda:self.active()['id']==edit['id'] and 'ImageOpen' in self.bounds())
        assert self.state()['choice'][quay['frameId']]==edit['id'] and self.state()['frameOrder'][3]==inserted
        by_id={s['id']:s for s in self.state()['sessions']}
        for s in [first,quay,edit]:
            assert sha(self.originals/(s['id']+'.png'))==s['result']['sha256']
            assert by_id[s['id']]['plan']==s['plan']
        assert by_id[parked]['draft']=='甲板上未提交的下一稿'
        assert by_id[quay['id']]['draft']=='第二张也有还没发的提示词'
        assert any(s['draft']=='另一幅没发出的原稿' for s in by_id.values())
        assert len(self.jobs())==3
        self.record('restart',active=edit['id'],choice=self.state()['choice'],frameOrder=self.state()['frameOrder'])
        pressed(c,'ImageToVideo')
        videos=lambda:run.get(self.data/'video-sessions.json')
        until(lambda:videos()['activeId']!='old-video')
        v=next(s for s in videos()['sessions'] if s['id']==videos()['activeId'])
        assert Path(v['firstFramePath'])==self.originals/(edit['id']+'.png')
        assert not v.get('versions') and not v.get('draftPrompt') and not v.get('lastOutputPath')
        assert len(videos()['sessions'])==2
        assert next(s for s in videos()['sessions'] if s['id']=='old-video')['draftPrompt']=='原视频稿不可被替换'
        from chat_continuity import find
        assert find(run.get(self.data/'sessions.json'))['draftInput']=='聊天中的未发草稿'
        assert not (self.root/'chat-request-body.json').exists()
        self.record('sole first frame',video=v['id'],image=edit['id'])
        self.snap('video')

    def import_dialog(self,path=None):
        from image_single_file_export import _dialog
        self.c.click('ArtImport')
        status=_dialog(self.c,path)
        assert status==('selected' if path else 'cancelled')
        time.sleep(.8)
    def detail(self,kind,name,crop=None,save=False,owner=None,later=False):
        c=self.c
        self.pick('ArtMaterialKind',kind)
        c.set_value('ArtMaterialName',name)
        if owner:self.pick('ArtWearer',owner)
        if save:self.toggle('ArtKeep')
        if later:self.toggle('ArtReuseNext')
        if crop:
            c.req('expand','ArtPrecision')
            time.sleep(.3)
            c.set_value('ArtSelectionCoordinates',crop)
            c.click('ArtSelectionAdd')
            assert '1' in self.text('ArtSelectionSummary')
        self.snap('detail-'+kind,True)
        self.close()
    def confirmation(self):
        self.boot()
        self.start()
        self.picture()
        c=self.c
        pressed(c,'ImageViewIdea')
        until(lambda:self.history.exists() and len(self.active()['draftPlan']['materials'])==4)
        old=self.active()['draftPlan']
        original=set((self.data/'image-materials').glob('*.png'))
        pressed(c,'ImageMaterials')
        self.toggle('ArtSavePicks')
        self.toggle('ArtUse3')
        c.click('ArtCamera')
        time.sleep(.5)
        self.pick('ArtIntent','phone')
        self.close('cancel')
        self.close('cancel')
        assert not self.state()['library'] and old==self.active()['draftPlan']
        self.record('cancel nested camera')
        pressed(c,'ImageMaterials')
        self.import_dialog(self.root/'harbor.png')
        self.detail('Object','一艘船','0,125,210,220',True)
        self.close('cancel')
        assert not self.state()['library'] and old==self.active()['draftPlan']
        assert original==set((self.data/'image-materials').glob('*.png'))
        self.record('cancel import leaves no file',files=len(original))
        pressed(c,'ImageMaterials')
        self.toggle('ArtSavePicks')
        self.import_dialog()
        assert c.req('check','ArtSavePicks')['isChecked']
        self.toggle('ArtUse3')
        self.close()
        assert self.state()['library']==old['materials'][:3]
        self.record('only final 3 saved')
        self.settings()
        source=self.send('platform')
        self.show('ImageRevise')
        pressed(c,'ImageMaterials')
        self.toggle('ArtCanvas')
        self.import_dialog()
        assert not c.req('check','ArtCanvas')['isChecked']
        self.import_dialog(self.root/'harbor.png')
        self.detail('Object','一艘船','0,125,210,220',True)
        assert not c.req('check','ArtCanvas')['isChecked']
        self.close()
        assert not self.active()['draftPlan']['canvas'] and self.active()['draftPlan']['materials'][-1]['name']=='一艘船'
        assert len(self.state()['library'])==4 and len(self.jobs())==1
        self.record('original stayed unchecked across cancel and import',parent=source['id'])
    def alternatives(self):
        self.boot()
        self.start()
        self.picture()
        c=self.c
        pressed(c,'ImageViewIdea')
        self.settings()
        task=self.send('platform')
        self.show('ImageSavePart')
        self.detail('Outfit','备用风衣','492,180,133,504',owner=task['plan']['materials'][2]['id'])
        saved=self.state()['library'][-1]
        assert self.active()['continuity'] is None
        self.show('ImageRevise')
        pressed(c,'ImageMaterials')
        self.toggle('ArtUse4')
        assert not c.req('check','ArtUse3')['isChecked'] and not c.req('check','ArtCarry')['isChecked']
        self.close()
        trial=self.active()['draftPlan']
        assert trial['following']==task['plan']['materials'] and trial['materials'][-1]==saved
        self.record('one look only',outfit=saved['name'])
        pressed(c,'ImageMaterials')
        self.toggle('ArtCarry')
        self.close()
        assert self.active()['draftPlan']['following'] is None
        assert self.active()['draftPlan']['materials'][-1]==saved
        self.record('carry forward')
        self.select(task['id'])
        self.area(task)
        pressed(c,'ImageMaterials')
        self.toggle('ArtUse4')
        self.close()
        assert self.active()['draftPlan']['focusId']==saved['id']
        pressed(c,'ImageMaterials')
        self.toggle('ArtUse3')
        self.close()
        assert len(self.active()['draftPlan']['materials'])==3
        pressed(c,'ImageSubmit')
        time.sleep(.48)
        assert self.active()['state']=='Draft' and len(self.jobs())==1
        self.record('lost sole reference blocks send',status=self.text('ImageStatus'))
        self.snap('blocked')
        pressed(c,'ImagePick0')
        self.pick('RepairReference',task['plan']['materials'][0]['id'])
        self.close()
        assert self.active()['draftPlan']['focusId']==task['plan']['materials'][0]['id']
        self.record('explicit correction')
        pressed(c,'ImagePick0')
        self.pick('RepairReference','canvas')
        self.close()
        filtered=self.active()['draftPlan']
        assert filtered['canvasOnly'] and not filtered['focusId']
        assert filtered['following']==task['plan']['materials'] and 'ImagePick1' not in self.bounds()
        pressed(c,'ImagePick0')
        assert c.req('selected','RepairReference')['id']=='canvas'
        self.close('secondary')
        assert not self.active()['draftPlan']['area'] and not self.active()['draftPlan']['canvasOnly']
        until(lambda:'整图重画' in self.text('ImageStatus'))
        self.snap('whole-image-warning')
        self.record('try on, then restore the full redraw',status=self.text('ImageStatus'))
    def inspiration(self):
        self.boot()
        self.start(top=True,pin=True)
        self.picture()
        c=self.c
        c.set_value('ImagePrompt','渡船')
        self.settings()
        orig=self.send('harbor')
        pressed(c,'ImageActions')
        c.click('ImagePinIdea')
        until(lambda:self.state()['inspirationId']==orig['id'])
        pressed(c,'NewSessionButton')
        self.snap('pinned')
        assert not self.active()['draftPlan']['canvas']
        self.record('pinned blank',visible=list(k for k in self.bounds() if 'Recent' in k or 'Inspiration' in k or 'History' in k))
        c.resize(470,690)
        self.snap('narrow')
        if 'RecentChatStrip' in self.bounds():
            pressed(c,'ImageContinueShortcut')
        else:
            pressed(c,'ImageHomeMore')
            c.click('ArtHomeStory')
        until(lambda:self.active()['draftPlan']['canvas'])
        assert self.active()['draftPlan']['canvas']['id']==orig['id']
        self.record('narrow uses chosen art')
        self.stop()
        def hidden(root):
            run.put(self.data/'appearance.json',dict(PaletteId='orbit',ArtworkId='orbit',ShowArtwork=False))
        self.start(hidden,top=True,pin=True)
        self.picture()
        c=self.c
        continued = self.active()
        pressed(c,'NewSessionButton')
        until(lambda:not self.active()['draftPlan']['canvas'])
        saved = next(row for row in self.state()['sessions'] if row['id'] == continued['id'])
        assert saved['draftPlan']['canvas'] == continued['draftPlan']['canvas']
        assert saved['draft'] == continued['draft']
        self.snap('hidden')
        assert not {'ImageStoryIdea','ImageContinueShortcut'} & self.bounds().keys()
        assert self.active()['draft']=='' and len(self.jobs())==1
        pressed(c,'ImageHomeMore')
        c.click('ArtHomeAngle')
        until(lambda:self.active()['draftPlan']['canvas'])
        assert self.active()['draftPlan']['canvas']['id']==orig['id']
        self.record('hidden art preference, explicit menu')

    def comparison(self):
        self.boot()
        self.start(top=True)
        self.picture()
        c=self.c
        pressed(c,'ImageViewIdea')
        self.settings()
        first=self.send('platform')
        self.show('ImageContinue')
        c.set_value('ImagePrompt','渔港换位')
        harbor=self.send('harbor')
        self.show('ImageSequence')
        c.click('ArtFaces')
        time.sleep(.52)
        self.snap('full',True)
        for index,box in enumerate(['146,20,355,748','434,25,453,743']):
            c.click('ArtMark'+str(index))
            time.sleep(.55)
            c.req('expand','ArtPrecision')
            time.sleep(.25)
            c.set_value('ArtSelectionCoordinates',box)
            c.click('ArtSelectionAdd')
            self.close()
            time.sleep(.5)
        self.snap('matched',True)
        self.close('cancel')
        self.close('cancel')
        actor=first['plan']['materials'][0]['id']
        by_id={s['id']:s for s in self.state()['sessions']}
        assert by_id[first['id']]['subjects'][actor]['left']<by_id[harbor['id']]['subjects'][actor]['left']
        self.record('same ID after swapping sides',actor=actor,boxes=[by_id[s['id']]['subjects'][actor] for s in (first,harbor)])
        self.show('ImageSavePart')
        self.detail('PersonView','跑动侧面','455,54,337,685',owner=actor)
        self.show('ImageBorrow')
        self.toggle('ArtUse0')
        c.req('expand','ArtAssignments')
        time.sleep(.3)
        self.pick('ArtAssign1',actor)
        self.toggle('ArtUse4')
        self.close()
        chosen=self.active()['draftPlan']['materials']
        assert [m['kind'] for m in chosen]==['Person','Outfit','PersonView']
        assert all(m['personId']==actor for m in chosen[1:])
        assert by_id[harbor['id']]['plan']['materials'][3]['personId']!=actor
        self.record('borrowed look assigned without changing source',bindings=chosen)
    def failure(self):
        self.boot()
        self.start(top=True)
        self.picture()
        c=self.c
        pressed(c,'ImageViewIdea')
        self.settings()
        task=self.active()
        shutil.copyfile(self.root/'platform.png',self.root/'wrong-order.png')
        rejected=self.send('wrong-order','Failed')
        assert rejected['result'] is None and rejected['plan']==task['draftPlan']
        self.record('untrusted image order rejected',message=rejected['error'])
        self.stop()
        self.start(top=True)
        self.picture()
        c=self.c
        assert self.active()['state']=='Failed' and len(self.jobs())==1
        pressed(c,'NewSessionButton')
        self.settled('ImagePrompt')
        assert self.active()['draft']=='' and not self.active()['draftPlan']['materials'] and not self.active()['draftPlan']['canvas']
        c.set_value('ImagePrompt','海滩上的一把伞')
        self.settings(6)
        plain=self.send('platform')
        assert 'conditioning' not in self.jobs()[-1] and not plain['result'].get('conditioning')
        self.record('ordinary blank after error',payload=list(self.jobs()[-1]))
        self.select(task['id'])
        assert self.active()['state']=='Failed' and self.active()['plan']==task['draftPlan']
        assert len(self.jobs())==2
    def background(self):
        self.boot()
        self.start(top=True)
        self.picture()
        c=self.c
        pressed(c,'ImageViewIdea')
        self.settings()
        task=self.active()
        shutil.copyfile(self.root/'platform.png',self.root/'hold-one.png')
        (self.root/'mode.txt').write_text('hold-one')
        pressed(c,'ImageSubmit')
        until(lambda:self.active()['state']=='Running' and len(self.jobs())==1)
        pressed(c,'NewSessionButton')
        self.settled('ImagePrompt')
        c.set_value('ImagePrompt','别盖住这里的月光')
        until(lambda:self.active()['draft']=='别盖住这里的月光')
        blank=self.active()
        (self.root/'resume').touch()
        until(lambda:any(s['id']==task['id'] and s['state']=='Completed' for s in self.state()['sessions']))
        assert self.active()==blank and len(self.jobs())==1
        self.select(task['id'])
        assert self.active()['plan']==task['draftPlan']
        self.record('completion owned by submitted picture',draft=blank['id'],output=task['id'])
    def ordinary(self):
        self.boot()
        self.start(top=True)
        self.picture()
        c=self.c
        c.window_text('雨A')
        run.wait_value(c,'ImagePrompt','雨A')
        c.window_key(run.con.VK_BACK)
        run.wait_value(c,'ImagePrompt','雨')
        self.settings(314)
        for i,description in enumerate(['雨夜站台','森林里的晨雾','一台橙色收音机','从山顶俯瞰河谷']):
            if i:
                pressed(c,'NewSessionButton')
                self.settled('ImagePrompt')
                self.settings(314+i)
            assert not self.active()['draftPlan']['materials'] and self.active()['draftPlan']['canvas'] is None
            c.set_value('ImagePrompt',description)
            item=self.send('platform')
            assert self.jobs()[-1]['prompt']==description and 'conditioning' not in self.jobs()[-1]
            assert len(self.jobs())==i+1 and item['batchSize']==1 and not item['plan']['direction']
        self.record('four independent seven-field controls')

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--client',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--story',type=Path,required=True)
    parser.add_argument('--scene',required=True)
    args=parser.parse_args()
    args.client=args.client.resolve(strict=True)
    args.out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        trial=Scenario(args,Path(tmp))
        try:
            getattr(trial,args.scene)()
            trial.stop()
            trial.report['status']='PASS'
        except Exception:
            trial.report['error']=traceback.format_exc()
            for log in ('initialization-exceptions.jsonl','error.txt','workspace-probe.log'):
                if (trial.root/log).exists(): shutil.copyfile(trial.root/log,args.out/log)
            if trial.c and trial.c.process: trial.report['exit']=run.proc.GetExitCodeProcess(trial.c.process)
            if trial.c:
                for dialog in [True,False]:
                    try: trial.snap('stopped-'+str(dialog),dialog)
                    except Exception: pass
            raise
        finally:
            if trial.c:trial.c.stop()
            if trial.history.exists():shutil.copyfile(trial.history,args.out/'history.json')
            trial.report['jobs']=trial.jobs()
            trial.report['sameForeground']=trial.foreground==win32gui.GetForegroundWindow()
            trial.save()

if __name__=='__main__': main()
