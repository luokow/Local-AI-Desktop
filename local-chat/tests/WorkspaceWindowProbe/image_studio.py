"""Image workspace regression using a private desktop and the existing single-PNG protocol."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import time
import traceback

from PIL import Image
from image_generation import FIXTURE, draft_detail_bounds, pressed, run, until, wait_for_workspace
from window_layout import normal_close
from design_parity import home_errors, model_group_errors


# Only the runtime is substituted. A fixed seed also selects the colored test target.
# A gate file keeps the second request open long enough to change the active draft.
SCRIPT = FIXTURE.replace("if mode == 'failure':", """
n = len((base/'received.jsonl').read_text().splitlines())
if mode.startswith('stop-') and int(mode[5:]) == n:
    mode = 'failure'
if mode.startswith('hold-') and int(mode[5:]) == n:
    import time
    emit('progress',message='正在等待')
    for _ in range(200):
        if (base/'resume').exists() or (base/('resume-'+str(n))).exists(): break
        time.sleep(.1)
    else: sys.exit(4)
if mode == 'failure':""").replace("elif (payload['width'],payload['height']) == (896,640):", """
    elif (payload['width'],payload['height']) == (720,1280):
        shutil.copyfile(base/('first.png' if payload['seed']==2147483647 else 'stripe.png' if payload['seed'] % 2 == 0 else 'other.png'),output)
    elif (payload['width'],payload['height']) == (896,640):""")


def check_borrowed_fit(copy, draft, carry):
    """Check the saved copy before a new selection can mask inherited references."""
    plan = copy['plan']
    assert plan['materials'] == draft['materials'], ('references', copy['id'], plan['materials'])
    assert plan['following'] == draft.get('following'), ('following', copy['id'], plan['following'])
    assert copy['continuity'] == carry, ('continuity', copy['id'], copy['continuity'])
    assert plan['canvas'] == dict(id=copy['id'], sha256=copy['local']['sha256'])
    assert plan['area'] is None and plan['focusId'] is None and not plan['canvasOnly']
    assert plan['direction'] is None and not copy['subjects'] and copy['draftPlan'] == plan


def verify(exe, out, root, result, section):
    (root/'generate.py').write_text(SCRIPT, encoding='utf-8')
    (root/'mode.txt').write_text('ok')
    # An asymmetric fixture distinguishes cropping, flipping and scaling from a blind copy.
    image = Image.new('RGB', (720, 1280), '#186e93')
    image.paste('#fbad52', (0, 0, 360, 640))
    image.paste('#a52439', (360, 640, 720, 1280))
    from PIL.PngImagePlugin import PngInfo
    metadata = PngInfo()
    metadata.add_text('parameters', 'PRIVATE_WORKFLOW_MARKER')
    image.save(root/'stripe.png', pnginfo=metadata)
    Image.new('RGB', (720, 1280), '#6251a2').save(root/'first.png')
    Image.new('RGB', (720, 1280), '#e4cf8b').save(root/'other.png')
    Image.new('RGB', (1024, 1024), '#3e8f76').save(root/'sample.png')
    data = root/'local-chat/data'
    history = lambda: run.get(data/'image-sessions.json')
    def active():
        h = history()
        return next(row for row in h['sessions'] if row['id'] == h['activeId'])
    def jobs():
        return [json.loads(l) for l in (root/'received.jsonl').read_text(encoding='utf-8').splitlines()]
    def landed(size):
        return len(history()['sessions']) >= size and not any(r['state'] == 'Running' for r in history()['sessions'])
    def app():
        c = run.Client(exe,root,False)
        c.extra_env.update(LOCAL_AI_USER_ROOT=str(root/'test-user'),LOCAL_AI_IMAGE_FIXTURE='1')
        c.preserve_reading=True
        return c
    c = app()
    def text(key):
        return c.req('value',key)['value']
    def settled(key):
        # WinUI can publish a result while the shared home-to-work transition
        # still moves the composer. Wait for the actual destination to settle.
        old=None
        def check():
            nonlocal old
            rect=c.req('rects')['bounds'].get(key)
            if not rect or rect!=old:
                old=rect
                return False
            point=f"{rect['x']+rect['w']/2:.3f},{rect['y']+rect['h']/2:.3f}"
            return c.req('hit-test-point',key,point)['ownsFirst']
        until(check,3)
    def dialog(label):
        c.req('capture-dialog')
        shutil.copyfile(root/'frame.png',out/(label+'.png'))
    def pick(key, value):
        c.req('select',key,str(value))
        assert c.req('selected',key)['id'] == str(value), key
    def choices():
        c.click('ImageParameters')
        until(lambda:text('ImageWidth'))
    def apply():
        assert c.req('dialog-primary-enabled')['enabled']
        assert c.req('dialog-choice','primary')['result']=='Primary'
        time.sleep(.35)
    def enter():
        c.start()
        wait_for_workspace(c)
        c.resize(1110,780)
        pressed(c,'ImageDockButton')
    prompt = '  雨后书店，玻璃门后有暖光  '
    try:
        if section in ('navigation','only-image','recent','recent-order'):
            # Seed two local originals without generation. Keep the escaped picker,
            # comparison and workspace as three distinct return points.
            only = section == 'only-image'
            originals = data/'generated-images'
            originals.mkdir(parents=True)
            rows = []
            for index, key in enumerate(('a'*32, 'b'*32)):
                file = originals/(key+'.png')
                shutil.copyfile(root/('first.png' if not index else 'other.png'),file)
                digest = hashlib.sha256(file.read_bytes()).hexdigest()
                rows.append(dict(id=key, state='Completed', prompt='同名图片', draft='草稿'+str(index),
                    settings=dict(width=720,height=1280), local=dict(origin='Disk',sha256=digest,length=file.stat().st_size)))
            if section in ('recent','recent-order'):
                # A saved inspiration is not a sort key. Match the same-name
                # originals by ID, including the one outside both recent slots.
                ordered = section == 'recent-order'
                for i, row in enumerate(rows):
                    row['updatedAt'] = f'2026-12-18T0{i+2}:00:00Z'
                source = dict(rows[0], id='e'*32, prompt='海湾插画', draft='保留的灵感原稿',
                              updatedAt='2026-12-18T01:00:00Z')
                shutil.copyfile(originals/(rows[0]['id']+'.png'), originals/(source['id']+'.png'))
                recent = dict(id='c'*32, state='Draft', draft='最近的文字草稿', updatedAt='2026-12-18T04:00:00Z')
                blank = dict(id='d'*32, state='Draft', draft='')
                transfer = dict(id='f'*32, state='Draft', draft='', fromWorkspace=True, updatedAt='2026-12-17T01:00:00Z')
                rows.extend([source, recent, transfer, blank])
                run.put(data/'image-sessions.json', dict(activeId=blank['id'], sessions=rows, inspirationId=source['id']))
                def arrange(root):
                    prefs = dict(RecentCount=7)
                    if ordered:
                        prefs.update(Pins=['image/'+rows[0]['id']],
                                     HistoryOrder=['image/'+r['id'] for r in (transfer,rows[1],source,recent)])
                        (data/'ui-language.txt').write_text('en-US',encoding='utf-8')
                    run.put(data/'reading-layout.json',dict(NavigationDock='top',UiFontSize=22 if ordered else 14,
                            InterfaceMotion=False,Workspaces=prefs))
                c.start(configure=arrange)
                wait_for_workspace(c)
                c.resize(1120,810)
                pressed(c,'ImageDockButton')
                expected = [rows[0],transfer] if ordered else [recent,rows[1]]
                result.update(dpi=c.dpi, landscape=[], opened=[], source=source['id'])
                names = ('ResumeRecentChat','SecondRecentChat')
                visible = lambda: c.req('rects')['bounds']
                def check_opened(row):
                    if row['state'] == 'Draft':
                        settled('ImageDraftHeading')
                        result.setdefault('draftViews', []).append(dict(
                            id=row['id'], bounds=draft_detail_bounds(visible()),
                            heading=text('ImageDraftHeading'), settings=text('ImageDraftSummary')))
                        assert ('Draft' if ordered else '草稿') in text('ImageDraftHeading')
                        if row['draft']:
                            assert text('ImageDraftText') == row['draft']
                    else:
                        assert 'ImageDraftDetails' not in visible()
                    assert c.req('selected','ImageHistory')['id'] == row['id']
                def check_layout(width, both):
                    c.resize(width,810)
                    until(lambda:'ImageHomeMore' in visible())
                    b = visible()
                    keys = (*names,'RecentChatStrip','ImageInspiration','ImageContinueShortcut',
                            'BrowseRecentChats','ImageComposerSurface','RecentImageThumbnail','SecondRecentImageThumbnail')
                    snap = {k:b.get(k) for k in keys}
                    result['landscape'].append(dict(width=width,bounds=snap))
                    c.shot(out/f"history-{width}.png")
                    assert 'RecentChatStrip' in b and 'ImageInspiration' not in b, snap
                    assert names[0] in b and (names[1] in b) is both, snap
                    strip,card = b['RecentChatStrip'],b['ImageComposerSurface']
                    assert all(abs(strip[k]-card[k])<=2 for k in ('x','w')),snap
                    issues = home_errors({'bounds':b},'image')
                    assert not issues,issues
                    if both:
                        first,second = (b[n] for n in names)
                        assert all(abs(first[k]-second[k])<=2 for k in ('y','w','h')),snap
                        assert ('RecentImageThumbnail' in b) is ordered and ('SecondRecentImageThumbnail' in b) is not ordered,snap
                        result['labels'] = [c.info(name)['accessibleName'] for name in names]
                    for key in ('ImageContinueShortcut','BrowseRecentChats',*names[:2 if both else 1]):
                        settled(key)
                    assert '海湾插画' in c.info('ImageContinueShortcut')['accessibleName']
                check_layout(1120,True)
                from footer_actions import open_settings
                def change_count(count):
                    if ordered:
                        c.resize(470,810)
                        c.click('SettingsButton')
                        c.popup_select('CompactSettingsPagePicker','GeneralSettingsSectionItem')
                        c.req('scroll-into-view','WorkspaceRecentCount','center')
                    else:
                        open_settings(c,'GeneralSettingsSectionItem','WorkspaceRecentCount')
                    c.set_value('WorkspaceRecentCount',str(count))
                    c.click('CloseSettingsButton')
                    until(lambda:'CloseSettingsButton' not in visible())
                    assert run.get(data/'reading-layout.json')['Workspaces']['RecentCount']==count
                    assert history()['activeId']==blank['id']
                change_count(0)
                hidden = visible()
                if ordered:
                    settled(names[0])
                    assert names[1] not in hidden and 'ImageContinueShortcut' not in hidden
                    assert c.info(names[0])['accessibleName']==result['labels'][0]
                    result['pinKept']=True
                else:
                    result['leaks']=sorted({'RecentChatStrip','ImageContinueShortcut','RecentImageThumbnail'} & hidden.keys())
                    c.shot(out/'history-off.png')
                    result['hiddenTitle']=text('ImageInspirationTitle') if 'ImageInspirationTitle' in hidden else None
                    assert not result['leaks'],result['leaks']
                    settled('ImageStoryIdea')
                    assert '末班渡船' in result['hiddenTitle'],result['hiddenTitle']
                    # Hidden actions remain in the input-card menu at each width.
                    for width in (1120, 420):
                        c.resize(width,780)
                        settled('ImageHomeMore')
                        bounds = visible()
                        pressed(c,'ImageHomeMore')
                        menus = [p['menuItemIds'] for p in c.req('open-tooltips')['popups']
                                 if p['isOpen'] and p['childType']=='MenuFlyoutPresenter']
                        assert len(menus) == 1, menus
                        for button, item in (('ImageViewIdea','ArtHomeAngle'),
                                             ('ImageWorldIdea','ArtHomeWorld'),
                                             ('ImageSceneIdea','ArtHomeScene')):
                            assert (item in menus[0]) == (button not in bounds), (width, button, menus, bounds)
                        c.window_key(run.con.VK_ESCAPE)
                        until(lambda:not any(p['isOpen'] and p['childType']=='MenuFlyoutPresenter'
                                             for p in c.req('open-tooltips')['popups']))
                    c.resize(420,780)
                    settled('ImageMoreIdeas')
                    pressed(c,'ImageMoreIdeas')
                    idea_menus = [p['menuItemIds'] for p in c.req('open-tooltips')['popups']
                            if p['isOpen'] and p['childType']=='MenuFlyoutPresenter']
                    direct = visible()
                    expected_ideas = [menu for button, menu in (
                        ('ImageViewIdea','ArtMoreViewIdea'), ('ImageWorldIdea','ArtMoreWorldIdea'),
                        ('ImageSceneIdea','ArtMoreSceneIdea')) if button not in direct]
                    assert idea_menus == [expected_ideas], (idea_menus, direct)
                    result['compactIdeas'] = idea_menus[0]
                    c.window_key(run.con.VK_ESCAPE)
                    until(lambda:not any(p['isOpen'] and p['childType']=='MenuFlyoutPresenter'
                                         for p in c.req('open-tooltips')['popups']))
                    assert history()['activeId']==blank['id'] and not text('ImagePrompt')
                    c.resize(1120,780)
                change_count(7)
                settled('ImageContinueShortcut')
                assert '海湾插画' in c.info('ImageContinueShortcut')['accessibleName']
                check_layout(470,False)
                pressed(c,names[0])
                until(lambda:history()['activeId']==expected[0]['id'])
                assert text('ImagePrompt')==expected[0]['draft']
                check_opened(expected[0])
                result['opened'].append(history()['activeId'])
                pressed(c,'NewSessionButton')
                until(lambda:history()['activeId']==blank['id'])
                c.resize(1120,810)
                settled(names[1])
                pressed(c,names[1])
                until(lambda:history()['activeId']==expected[1]['id'])
                assert text('ImagePrompt')==expected[1]['draft']
                check_opened(expected[1])
                result['opened'].append(history()['activeId'])
                pressed(c,'NewSessionButton')
                until(lambda:history()['activeId']==blank['id'])
                c.resize(470,810)
                settled('BrowseRecentChats')
                pressed(c,'BrowseRecentChats')
                browse = rows[1] if ordered else source
                c.click('BrowseImage_'+browse['id'])
                until(lambda:history()['activeId']==browse['id'])
                assert text('ImagePrompt')==browse['draft']
                result['browse']=history()['activeId']
                pressed(c,'NewSessionButton')
                until(lambda:history()['activeId']==blank['id'])
                # Erasing the wording does not sever the transfer. It is still
                # reachable via history and cannot be reused for an empty page.
                settled('BrowseRecentChats')
                pressed(c,'BrowseRecentChats')
                c.click('BrowseImage_'+transfer['id'])
                until(lambda:history()['activeId']==transfer['id'])
                assert not text('ImagePrompt') and active()['fromWorkspace']
                check_opened(transfer)
                result['transfer']=history()['activeId']
                settled('NewSessionButton')
                pressed(c,'NewSessionButton')
                until(lambda:history()['activeId']==blank['id'])
                settled('ImageContinueShortcut')
                pressed(c,'ImageContinueShortcut')
                until(lambda:(active().get('draftPlan',{}).get('canvas') or {}).get('id')==source['id'])
                result['continued']=active()['id']
                assert active()['id'] != source['id'] and text('ImagePrompt')
                assert 'ImageContinueShortcut' not in visible()
                settled('NewSessionButton')
                pressed(c,'NewSessionButton')
                until(lambda:history()['activeId']!=result['continued'])
                assert not text('ImagePrompt') and not active()['draftPlan']['canvas']
                normal_close(c)
                saved = {row['id']:row for row in history()['sessions']}
                assert all(saved[r['id']]['draft']==r['draft'] for r in rows[:-1])
                assert saved[result['continued']]['draftPlan']['canvas']['id']==source['id']
                assert not (root/'received.jsonl').exists()
                result['originalsKept']=True
                index = 0 if ordered else 1
                label = result['labels'][index]
                assert label.count('同名图片')==1 and expected[index]['draft'] in label, label
                return
            run.put(data/'image-sessions.json',dict(activeId=rows[0]['id'],sessions=rows))
            def configure(root):
                run.put(data/'reading-layout.json',dict(NavigationDock='top',UiFontSize=14,InterfaceMotion=False,
                    Workspaces=dict(ChatVisible=not only,VideoVisible=False,HanhuaVisible=False,ImageVisible=True)))
                if not only: (data/'ui-language.txt').write_text('en-US',encoding='utf-8')
            c.start(configure=configure)
            wait_for_workspace(c)
            c.resize(1120,780)
            if not only: pressed(c,'ImageDockButton')
            visible = lambda: c.req('rects')['bounds']
            until(lambda: 'ImageOpen' in visible())
            assert ('ChatModeItem' in visible()) is (not only)
            assert ('ImageBack' in visible()) is (not only)
            result.update(only=only,dpi=c.dpi,summaries=[])
            assert text('ImagePrompt')=='草稿0'
            def width_sample(state, goal):
                # Measure the *card*, allowing for non-client borders and for the
                # flat part of LandingColumnWidth around 720 DIP.
                width = goal + (245 if goal > 720 and state=='home' else 48)
                for attempt in range(5):
                    c.resize(width,780,allow_offscreen=True)
                    view = c.req('rects')
                    bounds = view['bounds']
                    actual = bounds['ImageComposerSurface']['w']
                    if abs(actual-goal) <= 1.5: break
                    width += goal-actual
                    if abs(actual-720) < 1 and goal>720: width += 96
                assert abs(actual-goal) <= 1.5,(state,goal,actual,width)
                errors = model_group_errors("image", view)
                assert not errors, (state, goal, actual, errors)
                shown = list({'ImageNext','ImageCompactSettings'} & bounds.keys())
                expected = 'ImageNext' if actual >= (680 if only else 780) else 'ImageCompactSettings'
                assert shown == [expected],(state,goal,actual,shown)
                box = bounds[expected]
                label = text(expected)
                result['summaries'].append(dict(state=state,goal=goal,actual=actual,visible=expected,box=box,label=label))
                assert label and box['w']>1 and box['h']>1 and box['y']+box['h']<=view['height']+1, result['summaries'][-1]
                return label
            def widths(state):
                narrow, gap, wide = (659,676,708) if only else (710,754,805)
                values = [width_sample(state,goal) for goal in (narrow,gap,wide,gap)]
                assert len({" ".join(value.split()) for value in values}) == 1, values
            widths('result')
            c.resize(470 if only else 1120,760)
            if only:
                pressed(c,'ImageActions')
                c.click('ImageCompactCompare')
            else:
                settled('ImageCompare')
                pressed(c,'ImageCompare')
            until(lambda:'ImageCompareChoice' in visible())
            c.focus('ImageCompareChoice')
            c.req('expand','ImageCompareChoice')
            until(lambda:c.info('ImageCompareChoice')['expanded'])
            c.window_key(run.con.VK_ESCAPE)
            until(lambda:not c.info('ImageCompareChoice')['expanded'])
            assert 'ImageComparePreview' in visible()
            result['pickerEscape']=True
            c.window_key(run.con.VK_ESCAPE)
            until(lambda:'ImageCompareChoice' not in visible())
            assert 'ImageOpen' in visible() and text('ImagePrompt')=='草稿0' and active()['id']==rows[0]['id']
            result['restoredFocus']=c.req('focused')['id']
            assert result['restoredFocus']==('ImageActions' if only else 'ImageCompare'),result['restoredFocus']
            c.resize(1120,780)
            settled('NewSessionButton')
            pressed(c,'NewSessionButton')
            until(lambda:'ImageHomeMore' in visible() and not text('ImagePrompt'))
            widths('home')
            assert not (root/'received.jsonl').exists()
            normal_close(c)
            saved = {row['id']:row for row in history()['sessions']}
            assert all(saved[r['id']]['draft']==r['draft'] for r in rows)
            result['originalsKept']=True
            return
        if section in ('local-mask', 'retained-canvas'):
            import win32con
            import win32file

            # Two private, identically titled originals, each with its own draft and attachment.
            originals, assets = data/'generated-images', data/'image-materials'
            originals.mkdir(parents=True)
            assets.mkdir()
            size = (97,63)
            a,b = 'a'*32,'b'*32
            source = Image.new('RGB',size,'#174168')
            source.paste('#1be360',(0,0,4,3))
            source.paste('#ff0000',(47,30,50,33))
            source.putpixel((96,62),(255,241,23))
            def seed(key, picture, note, attachment):
                path = originals/(key+'.png')
                picture.save(path)
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                shutil.copyfile(path,assets/(digest+'.png'))
                plan = dict(canvas=dict(id=key,sha256=digest),materials=[
                    dict(id=attachment,name='同名附件',kind='Object',sha256=digest,personId=None)])
                return dict(id=key,state='Completed',prompt='同名图',draft=note,plan=plan,draftPlan=plan,
                    settings=dict(width=97,height=63),local=dict(origin='Disk',sha256=digest,length=path.stat().st_size))
            rows = [seed(a,source,'甲手改稿','c'*32),seed(b,Image.new('RGB',size,'#904a21'),'乙手改稿','d'*32)]
            rows[0]['local']['sha256'] = rows[0]['local']['sha256'].upper()
            person = rows[0]['plan']['materials'][0]
            person['kind'] = 'Person'
            coat = dict(id='e'*32,name='同名造型',kind='Outfit',sha256=person['sha256'],personId=person['id'])
            rows[0]['plan']['materials'].append(coat)
            rows[0]['subjects'] = {person['id']:dict(left=.1,top=.2,right=.5,bottom=.8)}
            rows[0]['draftPlan'] = dict(rows[0]['plan'],following=[])
            doc = data/'image-sessions.json'
            run.put(doc,dict(activeId=a,sessions=rows))
            def current(key, note):
                until(lambda:active()['id']==key and 'ImageOpen' in c.req('rects')['bounds'] and text('ImagePrompt')==note)
            def shown(key):
                until(lambda:key in c.req('interactive-rects')['bounds'])
            def open_tool(key):
                bounds = c.req('rects')['bounds']
                if key=='ImagePick0' and 'ImagePickMore' in bounds:
                    c.click('ImagePickMore')
                    shown('PickMenuImageAdjustArea')
                    c.click('PickMenuImageAdjustArea')
                elif key in bounds:
                    c.click(key)
                else:
                    c.click('ImageActions')
                    shown('Compact'+key)
                    c.click('Compact'+key)
            def selection(precise=True):
                shown('ArtPrecision')
                if precise:
                    c.expand('ArtPrecision')
                    shown('ArtSelectionCoordinates')
            def tool(key, precise=True):
                open_tool(key)
                selection(precise)
            def put(coords):
                c.set_value('ArtSelectionCoordinates',coords)
                c.click('ArtSelectionAdd')
            def repair_state():
                return dict(prompt=text('RepairPrompt'),reference=c.req('selected','RepairReference')['id'],
                    protect=c.req('check','RepairProtect')['isChecked'],feather=text('RepairFeather'),
                    expanded='ArtSelectionCoordinates' in c.req('interactive-rects')['bounds'],
                    selection=text('ArtSelectionSummary'))
            def reject_repair(button='PrimaryButton'):
                pending = repair_state()
                with doc.open('rb') as held:
                    prior = held.read()
                    # dialog-choice waits for Closed. A rejected click must keep this editor open.
                    c.click(button)
                    until(lambda:'RepairStatus' in c.req('interactive-rects')['bounds']
                        and '未能保存生图记录' in text('RepairStatus'))
                    assert repair_state()==pending and doc.read_bytes()==prior
                assert c.req('dialog-primary-enabled')['enabled'] and repair_state()==pending
                assert doc.read_bytes()==prior
                return prior
            if section == 'retained-canvas':
                # Record even a rejected conditioning request before any protocol checks.
                (root/'generate.py').write_text("from pathlib import Path\nPath(__file__).with_name('received.jsonl').touch()\n",
                                                encoding='utf-8')
                original = originals/(b+'.png')
                kept = original.read_bytes()
                mask = dict(polygons=[[dict(x=x,y=y) for x,y in [(0,0),(.5,0),(.5,.5),(0,.5)]]])
                legacy = dict(rows[0]['draftPlan'],canvas=rows[1]['plan']['canvas'],area=mask,focusId=coat['id'])
                settings = dict(width=384,height=256,steps=8,cfg=2,seed=81)
                rows[0].update(draftPlan=legacy,draftSettings=settings,draftCount=2)
                # Another revision already has a legal, retained PNG. Its draft size is initially wrong.
                spare,good = '7'*32,'8'*32
                path = originals/(good+'.png')
                Image.new('RGB',(384,256),'#225588').save(path)
                legal = path.read_bytes()
                canvas = dict(id=good,sha256=hashlib.sha256(legal).hexdigest().upper())
                rows.append(dict(id=spare,state='Draft',parentId=good,draft='合法画幅手改稿',
                                 draftPlan=dict(legacy,canvas=canvas),draftSettings=dict(settings,width=512)))
                run.put(doc,dict(activeId=a,sessions=rows))
                enter()
                current(a,'甲手改稿')
                c.select('ImageHistory',b)
                current(b,'乙手改稿')
                before_delete = {r['id']:r for r in history()['sessions'] if r['id']!=b}
                c.click('DeleteImageSessionButton')
                apply()
                until(lambda:{r['id'] for r in history()['sessions']}=={a,spare})
                if active()['id']!=a: c.select('ImageHistory',a)
                current(a,'甲手改稿')
                normal_close(c)
                c=app()
                enter()
                current(a,'甲手改稿')
                previous = {r['id']:r for r in history()['sessions']}
                assert previous==before_delete and previous[a]['draftPlan']['canvas']==legacy['canvas']
                assert original.read_bytes()==kept and previous[a]['draftPlan']['materials']==[person,coat]
                def blocked(message):
                    prior = history()
                    c.click('ImageSubmit')
                    until(lambda:message in text('ImageStatus'))
                    assert history()==prior and not (root/'received.jsonl').exists()
                blocked('适配副本')
                # Same dimensions, wrong pixels. Do not even offer to fit this substitution.
                original.write_bytes((originals/(a+'.png')).read_bytes())
                open_tool('ImagePick0')
                until(lambda:'原图已变化' in text('ImageStatus'))
                assert 'ArtFitPicture' not in c.req('interactive-rects')['bounds'] and active()==previous[a]
                original.write_bytes(kept)
                open_tool('ImagePick0')
                shown('ArtFitPicture')
                c.req('dialog-choice','cancel')
                until(lambda:'ArtFitPicture' not in c.req('interactive-rects')['bounds'])
                assert active()['id']==a and {r['id']:r for r in history()['sessions']}==previous
                open_tool('ImagePick0')
                shown('ArtFitPicture')
                apply()
                selection()
                assert '在图上圈出' in text('ArtSelectionSummary') and text('RepairPrompt')=='甲手改稿'
                assert c.req('selected','RepairReference')['id']==coat['id']
                put('375,248,9,8')
                apply()
                until(lambda:active()['draftPlan'].get('focusId')==coat['id'] and active()['id'] not in previous)
                fitted = active()
                assert fitted['local']['origin']=='Resized' and fitted['parentId']==b and fitted['frameId']==a
                assert fitted['draftSettings']==settings and fitted['draftCount']==2 and fitted['draft']=='甲手改稿'
                assert fitted['draftPlan']['canvas']['id']==fitted['id'] and fitted['draftPlan']['following']==[]
                assert fitted['draftPlan']['materials']==[person,coat] and fitted['draftPlan']['area']['polygons']!=mask['polygons']
                with Image.open(originals/(fitted['id']+'.png')) as copy:
                    assert copy.size==(384,256) and copy.convert('RGB').getpixel((192,128))==(144,74,33)
                assert {r['id']:r for r in history()['sessions']}=={**previous,fitted['id']:fitted}
                c.select('ImageHistory',spare)
                until(lambda:active()['id']==spare and text('ImagePrompt')=='合法画幅手改稿')
                blocked('384 × 256')
                choices()
                c.set_value('ImageWidth','384')
                apply()
                tool('ImagePick0')
                assert c.req('selected','RepairReference')['id']==coat['id']
                put('15,20,30,40')
                Image.new('RGB',(384,256),'#ff0011').save(path)
                c.click('PrimaryButton')
                until(lambda:'原图已变化' in text('RepairStatus'))
                assert active()['draftPlan']==previous[spare]['draftPlan']
                path.write_bytes(legal)
                apply()
                until(lambda:len(active()['draftPlan']['area']['polygons'])==2)
                revised = active()
                assert revised['id']==spare and revised['draftPlan']['canvas']==canvas
                assert revised['draftPlan']['materials']==[person,coat] and revised['draftPlan']['focusId']==coat['id']
                Image.new('RGB',(384,256),'#ff0011').save(path)
                blocked('原图已变化')
                path.write_bytes(legal)
                # A valid submit must reach the history write. Deny that write so no generator can run.
                with doc.open('rb'):
                    blocked('未能保存生图记录')
                normal_close(c)
                c=app()
                enter()
                until(lambda:active()['id']==spare and text('ImagePrompt')=='合法画幅手改稿')
                assert {r['id']:r for r in history()['sessions']}=={a:previous[a],spare:revised,fitted['id']:fitted}
                for row in rows[:2]:
                    digest = row['local']['sha256'].lower()
                    assert hashlib.sha256((originals/(row['id']+'.png')).read_bytes()).hexdigest()==digest
                    assert hashlib.sha256((assets/(digest+'.png')).read_bytes()).hexdigest()==digest
                assert original.read_bytes()==kept and path.read_bytes()==legal and not (root/'received.jsonl').exists()
                result['retainedCanvas']=dict(deleted=b,owner=a,copy=fitted['id'],other=spare,originalSize=[97,63],
                    copySize=[384,256],mismatchBlocked=True,replacedBlocked=True,reopened=True,requests=0)
                return
            enter()
            current(a,'甲手改稿')
            for row in (rows[1],rows[0]):
                c.select('ImageHistory',row['id'])
                current(row['id'],row['draft'])
            tool('ImageSavePart')
            pick('ArtMaterialKind','Outfit')
            shown('ArtWearer')
            pick('ArtWearer',person['id'])
            c.set_value('ArtMaterialName',coat['name'])
            assert c.req('dialog-primary-enabled')['enabled']  # untouched = whole image
            put('90,57,8,6')
            assert not c.req('dialog-primary-enabled')['enabled']
            c.click('ArtSelectionReset')
            assert c.req('dialog-primary-enabled')['enabled']
            put('0,0,4,3')
            put('89,58,8,6')
            assert not c.req('dialog-primary-enabled')['enabled']  # no stale previous crop
            put('89,57,8,6')
            apply()
            until(lambda:history().get('library'))
            crop = history()['library'][-1]
            with Image.open(assets/(crop['sha256']+'.png')) as saved:
                assert saved.size==(8,6) and saved.convert('RGB').tobytes()==source.crop((89,57,97,63)).tobytes()
            tool('ImageRetouch')
            c.req('check','ArtSelectionMarker','toggle')
            put('0,0')
            assert '选入 1' in text('ArtSelectionSummary')
            put('8,10')  # The blue region surrounds a red island. Keep the previous green corner only.
            assert '画笔' in text('ArtSelectionSummary')
            c.req('check','ArtSelectionBrush','toggle')
            put('96,62')
            assert '选入 2' in text('ArtSelectionSummary')
            c.click('ArtSelectionUndo')
            assert '选入 1' in text('ArtSelectionSummary')
            put('89,57,8,6')
            c.req('check','ArtSelectionSubtract','toggle')
            put('91,58,4,4')
            c.req('check','ArtSelectionSubtract','toggle')
            put('92,59,2,2')
            c.set_value('StudioLettering','甲的排字手改稿')
            pick('StudioPaintMethod','restore')
            shown('StudioReference')
            def choose(path):
                c.click('StudioReference')
                assert run.drive_native_file_picker(c,path)==('selected' if path else 'cancelled')
                until(lambda:c.info('StudioReference')['enabled'])
            bad = root/'bad.png'
            bad.write_bytes(b'not a PNG')
            replacement = root/'replacement.png'
            color = (187,45,180)
            Image.new('RGB',size,color).save(replacement)
            choose(originals/(b+'.png'))
            assert c.req('dialog-primary-enabled')['enabled']
            choose(bad)
            assert not c.req('dialog-primary-enabled')['enabled'] and len(history()['sessions'])==2
            choose(replacement)
            choose(None)
            assert c.info('StudioReference')['label']==replacement.name
            apply()
            shown('StudioShowOriginal')
            dialog('local-mask')
            # An open Windows reader prevents the atomic history replacement.
            # The failed version must leave neither a file nor a session behind.
            with doc.open('rb') as held:
                before = held.read()
                apply()
                shown('StudioReference')
                assert '保存失败' in text('StudioEditHint')
                assert c.req('selected','StudioPaintMethod')['id']=='restore'
                assert c.info('StudioReference')['label']==replacement.name
                assert '选入 3 处，扣除 1 处' in text('ArtSelectionSummary')
                assert doc.read_bytes()==before and {p.stem for p in originals.glob('*.png')}=={a,b}
            # A previous preview exists. A locked source must not reuse those bytes.
            snapshot = doc.read_bytes()
            held_source = win32file.CreateFile(str(originals/(a+'.png')),win32con.GENERIC_READ,0,None,win32con.OPEN_EXISTING,0,None)
            try:
                c.click('PrimaryButton')
                until(lambda:'StudioEditHint' in c.req('interactive-rects')['bounds']
                    and '读取原图' in text('StudioEditHint'))
                assert c.req('selected','StudioPaintMethod')['id']=='restore'
                assert c.info('StudioReference')['label']==replacement.name
                assert '选入 3 处，扣除 1 处' in text('ArtSelectionSummary')
                assert doc.read_bytes()==snapshot and {p.stem for p in originals.glob('*.png')}=={a,b}
                pick('StudioPaintMethod','ink')
                assert text('StudioLettering')=='甲的排字手改稿'
                pick('StudioPaintMethod','restore')
            finally:
                held_source.Close()
            assert c.req('dialog-primary-enabled')['enabled'] and 'StudioReference' in c.req('interactive-rects')['bounds']
            apply()
            shown('StudioShowOriginal')
            apply()
            until(lambda:len(history()['sessions'])==3)
            edited = active()
            assert edited['parentId']==a and edited['local']['origin']=='Composite'
            expected = source.copy()
            expected.paste(color,(0,0,4,3))
            expected.paste(color,(89,57,97,63))
            expected.paste(source.crop((91,58,95,62)),(91,58))
            expected.paste(color,(92,59,94,61))
            with Image.open(originals/(edited['id']+'.png')) as saved:
                assert saved.size==size and saved.convert('RGBA').tobytes()==expected.convert('RGBA').tobytes()
            current(edited['id'],'甲手改稿')
            c.select('ImageHistory',a)
            current(a,'甲手改稿')
            before = active()['draftPlan']
            open_tool('ImagePick0')
            shown('ArtFitPicture')
            c.req('dialog-choice','cancel')
            until(lambda:'ArtFitPicture' not in c.req('interactive-rects')['bounds'])
            assert active()['id']==a and active()['draftPlan']==before and len(history()['sessions'])==3
            open_tool('ImagePick0')
            shown('ArtFitPicture')
            apply()
            selection()
            fitted = active()
            assert fitted['parentId']==a and fitted['local']['origin']=='Resized'
            assert fitted['draft']=='甲手改稿' and fitted['draftPlan']['following']==[]
            assert fitted['draftPlan']['materials']==[person,coat]
            # On the original itself the completed picture and the pending edit are independent.
            assert fitted['plan']['materials']==fitted['continuity']==[person,coat]
            assert not fitted['subjects']
            w,h = fitted['settings']['width'],fitted['settings']['height']
            assert (w,h)==(384,256) and (fitted['draftSettings']['width'],fitted['draftSettings']['height'])==(w,h)
            with Image.open(originals/(fitted['id']+'.png')) as saved:
                assert saved.size==(w,h)
                fitted_pixels = saved.convert('RGB').tobytes()
                assert saved.convert('RGB').getpixel((w//2,h//2))==(255,0,0)
            put(f'{w-8},{h-6},8,6')
            pick('RepairReference',crop['id'])
            correction = '甲适配后手改，保留圈内'
            c.set_value('RepairPrompt',correction)
            c.set_value('RepairFeather','7')
            assert c.req('check','RepairProtect','toggle')['isChecked']
            reject_repair()
            apply()
            until(lambda:active()['draftPlan'].get('focusId')==crop['id'])
            trial = active()['draftPlan']
            assert active()['id']==fitted['id'] and active()['draft']==correction and len(history()['sessions'])==4
            assert trial['area']['protect'] and trial['area']['feather']==7/h
            assert trial['materials']==[person,crop] and trial['following']==[] and trial['canvas']['id']==fitted['id']
            points = trial['area']['polygons'][0]
            assert [(round(p['x']*(w-1)),round(p['y']*(h-1))) for p in points]==[
                (w-8,h-6),(w-1,h-6),(w-1,h-1),(w-8,h-1)]
            normal_close(c)
            c=app()
            enter()
            current(fitted['id'],correction)
            assert active()['draftPlan']==trial
            for action in ('cancel','reject-update','reject-redraw','primary'):
                tool('ImagePick0',precise=False)
                shown('RepairReference')
                assert c.req('selected','RepairReference')['id']==crop['id']
                pick('RepairReference',coat['id'])
                if action=='primary':
                    apply()
                    until(lambda:active()['draftPlan'].get('focusId')==coat['id'])
                    continue
                unmodified = doc.read_bytes()
                if action!='cancel':
                    c.set_value('RepairPrompt','取消这次改动')
                    reject_repair('SecondaryButton' if action=='reject-redraw' else 'PrimaryButton')
                c.req('dialog-choice','cancel')
                until(lambda:'ArtPrecision' not in c.req('interactive-rects')['bounds'])
                assert doc.read_bytes()==unmodified and text('ImagePrompt')==correction
                assert active()['draftPlan']==trial
                if action=='reject-update':
                    # Switching saves memory again, exposing a partial rollback of the draft or its undo record.
                    prior = active()
                    c.select('ImageHistory',b)
                    current(b,'乙手改稿')
                    assert next(s for s in history()['sessions'] if s['id']==fitted['id'])==prior
                    c.select('ImageHistory',fitted['id'])
                    current(fitted['id'],correction)
            restored = active()['draftPlan']
            assert restored['area']==trial['area'] and restored['following']==[] and history()['library']==[crop]
            assert restored['materials']==[person,coat] and len(history()['sessions'])==4
            assert any(s['id']==edited['id'] and s['parentId']==a for s in history()['sessions'])
            for row in rows:
                prior = next(s for s in history()['sessions'] if s['id']==row['id'])
                assert prior['draft']==row['draft'] and prior['draftPlan']['materials']==row['draftPlan']['materials']
                if row['id']==a:
                    assert prior['draftPlan']==before
                assert prior['plan']['materials']==row['plan']['materials']
                digest = row['local']['sha256'].lower()
                assert hashlib.sha256((originals/(row['id']+'.png')).read_bytes()).hexdigest()==digest
                assert hashlib.sha256((assets/(digest+'.png')).read_bytes()).hexdigest()==digest
            # The result action creates a draft instead of updating the fitted picture.
            current(fitted['id'],correction)
            tool('ImageRepair')
            put('9,10 23,12 17,23')
            pick('RepairReference',person['id'])
            revision = '甲另起手改稿，不覆盖适配副本'
            c.set_value('RepairPrompt',revision)
            c.set_value('RepairFeather','5')
            prior = json.loads(reject_repair())
            apply()
            until(lambda:active()['draft']==revision and text('ImagePrompt')==revision)
            child = active()
            plan = child['draftPlan']
            assert child['state']=='Draft' and child['parentId']==fitted['id'] and plan['canvas']['id']==fitted['id']
            assert plan['focusId']==person['id'] and not plan['area']['protect'] and plan['area']['feather']==5/h
            assert [(round(p['x']*(w-1)),round(p['y']*(h-1))) for p in plan['area']['polygons'][0]]==[(9,10),(23,12),(17,23)]
            previous = {s['id']:s for s in prior['sessions']}
            saved = history()
            assert child['id'] not in previous and len(saved['sessions'])==len(previous)+1
            assert {s['id']:s for s in saved['sessions']}=={**previous,child['id']:child}
            assert saved['frameOrder']==prior['frameOrder']
            c.select('ImageHistory',b)
            current(b,'乙手改稿')
            c.select('ImageHistory',fitted['id'])
            current(fitted['id'],correction)
            assert active()['draftPlan']==restored
            # An older draft can already contain a mask on another session's
            # small original. Keep its chosen reference, never reuse its grid.
            normal_close(c)
            old = '9'*32
            ref = rows[1]['plan']['materials'][0]
            legacy = dict(canvas=before['canvas'],materials=[ref],following=[],focusId=ref['id'],
                area=dict(polygons=[[dict(x=x,y=y) for x,y in [(0,0),(.4,0),(.4,.3),(0,.3)]]]))
            guest = dict(ref,id='f'*32,kind='Person')
            cast = [guest,dict(coat,id='1'*32,sha256=ref['sha256'],personId=guest['id'])]
            # Explicit future choices can differ from an empty current selection.
            # Without a following field the current cast carries forward.
            variants = [
                ('8'*32,'只借底图，后续另选',dict(canvas=before['canvas'],materials=[],following=cast,
                    area=legacy['area'],canvasOnly=True),None),
                ('7'*32,'沿用自选人物',dict(canvas=before['canvas'],materials=cast,
                    direction=dict(camera='俯拍',prop='',facing='',interaction='',occlusion='',
                        positions=[dict(id=guest['id'],place='左侧',gaze='')])),guest['id'])]
            doc_data = history()
            doc_data['sessions'].append(dict(id=old,state='Draft',parentId=a,draft='旧修订另选参考',
                draftPlan=legacy,draftSettings=dict(width=512,height=512,steps=8,cfg=2,seed=81),draftCount=2))
            for key,note,plan,_ in variants:
                doc_data['sessions'].append(dict(id=key,state='Draft',parentId=a,draft=note,draftPlan=plan))
            doc_data['activeId'] = old
            run.put(doc,doc_data)
            c=app()
            enter()
            until(lambda:active()['id']==old and text('ImagePrompt')=='旧修订另选参考')
            c.click('ImageSubmit')
            until(lambda:'适配副本' in text('ImageStatus'))
            assert active()['id']==old and not (root/'received.jsonl').exists()
            open_tool('ImagePick0')
            shown('ArtFitPicture')
            # SaveImages has now normalized the older, partially populated records.
            untouched = {s['id']:s for s in history()['sessions']}
            apply()
            selection()
            assert '在图上圈出' in text('ArtSelectionSummary')
            assert c.req('selected','RepairReference')['id']==ref['id']
            initial = active()
            check_borrowed_fit(initial,legacy,[])
            put('6,5,15,10')
            apply()
            until(lambda:active()['draftPlan'].get('focusId')==ref['id'])
            revised=active()
            assert revised['plan']==initial['plan'] and revised['draftPlan']['following']==[]
            assert revised['parentId']==a and revised['frameId']==old and revised['draft']=='旧修订另选参考'
            assert revised['draftSettings']==dict(width=w,height=h,steps=8,cfg=2,seed=81) and revised['draftCount']==2
            assert revised['draftPlan']['materials']==[ref] and revised['draftPlan']['canvas']['id']==revised['id']
            assert revised['draftPlan']['area']['polygons']!=legacy['area']['polygons']
            prior=next(s for s in history()['sessions'] if s['id']==old)
            assert prior['draftPlan']['area']['polygons']==legacy['area']['polygons'] and prior['draftPlan']['canvas']==before['canvas']
            assert next(s for s in history()['sessions'] if s['id']==a)['draftPlan']==before
            assert next(s for s in history()['sessions'] if s['id']==b)['draft']=='乙手改稿'
            assert next(s for s in history()['sessions'] if s['id']==child['id'])==child
            descendants = {}
            result['fittedReferences'] = {}
            def exercise_copy(copy, owner, carry, actor=None):
                current(copy['id'],copy['draft'])
                assert copy['parentId']==a and copy['frameId']==copy['seriesId']==owner
                assert copy['local']['origin']=='Resized'
                with Image.open(originals/(copy['id']+'.png')) as saved:
                    assert saved.size==(w,h) and saved.convert('RGB').tobytes()==fitted_pixels
                def ids(items):
                    return None if items is None else [m['id'] for m in items]
                trace = result['fittedReferences'][owner] = dict(copyId=copy['id'],parentId=copy['parentId'],
                    materials=ids(copy['plan']['materials']),following=ids(copy['plan']['following']),
                    continuity=ids(copy['continuity']))
                for action in ('ImageContinue','ImageSequence'):
                    open_tool(action)
                    if action=='ImageSequence':
                        shown('ArtBranch')
                        trace['comparePeople'] = c.info('ArtFaces')['enabled']
                        assert trace['comparePeople']==(actor is not None)
                        if actor:
                            c.click('ArtFaces')
                            shown('ArtSubject')
                            trace['personId'] = c.req('selected','ArtSubject')['id']
                            assert trace['personId']==actor
                            c.req('dialog-choice','cancel')
                            shown('ArtBranch')
                        c.click('ArtBranch')
                    until(lambda:active()['state']=='Draft' and active()['parentId']==copy['id'])
                    child = active()
                    trace['branch' if action=='ImageSequence' else 'next'] = dict(id=child['id'],
                        series=child['seriesId'],materials=ids(child['draftPlan']['materials']))
                    assert child['frameId']==child['id']
                    assert child['seriesId']==(owner if action=='ImageContinue' else child['id'])
                    assert child['draftPlan']['materials']==carry and child['draftPlan']['canvas'] is None
                    assert child['draftPlan']['area'] is None and child['draftPlan']['following'] is None
                    descendants[child['id']] = child
                    c.select('ImageHistory',copy['id'])
                    current(copy['id'],copy['draft'])
                assert active()==copy
                descendants[copy['id']] = copy

            exercise_copy(revised,old,[])
            for key,note,plan,actor in variants:
                c.select('ImageHistory',key)
                until(lambda:active()['id']==key and text('ImagePrompt')==note)
                open_tool('ImagePick0')
                shown('ArtFitPicture')
                apply()
                selection(precise=False)
                variant = active()
                check_borrowed_fit(variant,plan,cast)
                assert variant['draft']==note and c.req('selected','RepairReference')['id']=='canvas'
                c.req('dialog-choice','cancel')
                until(lambda:'ArtPrecision' not in c.req('interactive-rects')['bounds'])
                exercise_copy(variant,key,cast,actor)
            normal_close(c)
            c=app()
            enter()
            current(variant['id'],variant['draft'])
            for row in (rows[1],revised):
                c.select('ImageHistory',row['id'])
                current(row['id'],row['draft'])
            reopened = history()
            expected_rows = {**untouched,**descendants}
            # Each source gets its own copy, next frame and branch. No IDs can be reused.
            assert len(expected_rows)==len(untouched)+3*(1+len(variants))
            assert len(reopened['sessions'])==len(expected_rows) and reopened['library']==[crop]
            by_id = {s['id']:s for s in reopened['sessions']}
            for key,expected_row in expected_rows.items():
                assert by_id.get(key)==expected_row, key
            for row in rows:
                digest = row['local']['sha256'].lower()
                assert hashlib.sha256((originals/(row['id']+'.png')).read_bytes()).hexdigest()==digest
                assert hashlib.sha256((assets/(digest+'.png')).read_bytes()).hexdigest()==digest
            assert not (root/'received.jsonl').exists()
            result['localMask']=dict(parent=a,other=b,child=edited['id'],crop=crop['sha256'],pixelsChecked=97*63,
                fitted=fitted['id'],fittedSize=[w,h],saveRetried=True,protectedCenter=9,legacyCopy=revised['id'],
                sourceReadRetried=True,updateRetried=True,updateCancelled=True,redrawCancelled=True,revisionRetried=child['id'],
                initialOutfit=coat['id'],reopenedOutfit=trial['focusId'],restoredOutfit=restored['focusId'])
            return
        if section == 'board_export':
            from io import BytesIO
            import win32con
            import win32file
            import zipfile

            a, b, old, shared, foreign, alternate, peer = [key * 32 for key in 'abcdef1']
            order = [a, b, old, shared]
            scoped = a + '/' + shared
            legacy, previous = {shared: foreign}, {shared: peer}
            drafts = {a: '甲的手改稿', b: '甲的旁稿', old: '旧图未发稿', shared: '甲同格手改稿',
                      foreign: '乙同格独立稿', alternate: '甲备选的下一稿', peer: '乙备选的下一稿'}
            doc, sources, assets = data/'image-sessions.json', data/'generated-images', data/'image-materials'
            originals, attachments, submitted, asset_bytes = {}, {}, {}, {}
            def board(directory):
                sources.mkdir()
                assets.mkdir()
                rows = []
                # Versions are stored newest first. Only the legacy choice belongs to B.
                for key, source in [(alternate, '#655366'), (peer, '#932219'), (a, 'first'), (b, 'other'),
                                    (old, 'stripe'), (shared, '#247456'), (foreign, '#443b96')]:
                    path = sources/(key+'.png')
                    if source.startswith('#'):
                        Image.new('RGB', (720,1280), source).save(path)
                    else:
                        shutil.copyfile(directory/(source+'.png'), path)
                    originals[key] = path.read_bytes()
                    receipt = dict(seed=1, elapsed=1)
                    if key != old:
                        receipt['sha256'] = hashlib.sha256(originals[key]).hexdigest()
                    in_b = key in (foreign, peer)
                    row = dict(id=key, frameId=shared if in_b or key == alternate else key,
                               seriesId=foreign if in_b else a, state='Completed', prompt='同名画面', draft=drafts[key],
                               settings=dict(width=720, height=1280, steps=4, cfg=1, seed=-1), result=receipt)
                    if key not in (old, b):
                        # A draft attachment is neither the generated image nor the submitted plan.
                        buf = BytesIO()
                        Image.new('RGB', (24,24), '#4a721e' if key == a else source).save(buf, format='PNG')
                        digest = hashlib.sha256(buf.getvalue()).hexdigest()
                        asset_bytes[digest] = buf.getvalue()
                        attachments[key] = dict(id=str(len(attachments)+2)*32, name=drafts[key]+'附件',
                                                kind='Person' if in_b else 'Object', sha256=digest, personId=None)
                        row['draftPlan'] = dict(materials=[attachments[key]])
                    if key == foreign:
                        digest = receipt['sha256']
                        asset_bytes[digest] = originals[key]
                        submitted[key] = [dict(id='7'*32, name='乙原人物', kind='Person', sha256=digest, personId=None)]
                        row['plan'] = dict(materials=submitted[key])
                    rows.append(row)
                for digest, content in asset_bytes.items():
                    (assets/(digest+'.png')).write_bytes(content)
                run.put(doc, dict(activeId=a, sessions=rows, frameOrder=order, choice=legacy, previousChoice=previous))

            def check_saved(saved, key, sequence, choices, undo):
                assert saved['activeId'] == key and saved['frameOrder'] == sequence, (key, saved['frameOrder'])
                assert saved['choice'] == choices and saved['previousChoice'] == undo, (saved['choice'], saved['previousChoice'])
                rows = {s['id']: s for s in saved['sessions']}
                assert len(saved['sessions']) == len(rows) and rows.keys() == drafts.keys()
                for k, row in rows.items():
                    assert row['state'] == 'Completed' and row['prompt'] == '同名画面' and row['draft'] == drafts[k], k
                    assert row['seriesId'] == (foreign if k in (foreign, peer) else a), k
                    assert row['frameId'] == (shared if k in (foreign, peer, alternate) else k), k
                    expected = [attachments[k]] if k in attachments else []
                    assert row['plan']['materials'] == submitted.get(k, []) and row['draftPlan']['materials'] == expected, k
                assert not rows[old]['result'].get('sha256'), 'Unopened legacy original was silently confirmed'

            def current(key):
                until(lambda: active()['id'] == key and 'ImageOpen' in c.req('rects')['bounds'] and text('ImagePrompt') == drafts[key])
                assert c.req('selected','ImageHistory')['id'] == key
                if key in attachments:
                    assert attachments[key]['name'] in c.info('ImagePick0')['accessibleName'], key

            def open_board(key):
                current(key)
                if 'ImageSequence' in c.req('rects')['bounds']:
                    c.click('ImageSequence')
                else:
                    pressed(c,'ImageActions')
                    c.click('CompactImageSequence')
                until(lambda:'ArtLater0' in c.req('interactive-rects')['bounds'])

            def closed():
                until(lambda:'ArtAdopt' not in c.req('interactive-rects')['bounds'])

            def rejected(button, marker, before, reason):
                controls = ('ArtAdopt','ArtUndoChoice')
                enabled = [c.info(item)['enabled'] for item in controls]
                assert c.req('check','ArtLink')['isChecked']
                # dialog-choice waits for Closed. A retry must show the new reason, not the last failure.
                c.click(button)
                def after_attempt():
                    shown = c.req('interactive-rects')['bounds']
                    if 'ArtAdopt' not in shown or ('ArtSeriesNotice' in shown and reason in text('ArtSeriesNotice')):
                        return shown
                visible = until(after_attempt)
                assert 'ArtAdopt' in visible, (button, 'Board closed on rejection', text('ImageStatus'),
                                               doc.read_bytes() == before)
                notice = text('ArtSeriesNotice')
                assert reason in notice and c.req('check','ArtLink')['isChecked'], notice
                assert '当前' in c.info(marker)['accessibleName'] and c.info(button)['enabled'], marker
                assert [c.info(item)['enabled'] for item in controls] == enabled
                assert c.req('selected','ImageHistory')['id'] == json.loads(before)['activeId']
                assert doc.read_bytes() == before and not list(data.glob('image-sessions.json.*.tmp'))
                return dict(button=button, current=marker, notice=notice, historySha256=hashlib.sha256(before).hexdigest())

            def refused(button, marker, retry=False):
                if not retry:
                    assert c.req('check','ArtLink','toggle')['isChecked']
                with doc.open('rb') as held:
                    before = held.read()
                    result.setdefault('rejections', []).append(rejected(button, marker, before, '未能保存'))
                return before

            def locked_undo(previewed):
                def move_earlier():
                    open_board(alternate)
                    assert ' · 选用 · 当前' in c.info('ArtVersion1_1')['accessibleName']
                    c.click('ArtEarlier1')
                    assert c.req('check','ArtLink','toggle')['isChecked']
                before = doc.read_bytes()
                if previewed:
                    move_earlier()
                lock = win32file.CreateFile(str(sources/(shared+'.png')), win32con.GENERIC_READ, 0, None,
                                            win32con.OPEN_EXISTING, 0, None)
                try:
                    if not previewed:
                        move_earlier()
                    refusal = rejected('ArtUndoChoice', 'ArtVersion0_1', before, '无法核对')
                    assert '第 1 张' in text('ArtFrame') and ' · 选用 · 当前' in c.info('ArtVersion0_1')['accessibleName']
                finally:
                    lock.Close()
                check_saved(history(), alternate, moved, {**legacy, scoped: alternate}, {**previous, scoped: shared})
                result.setdefault('originalRejections', []).append(dict(refusal, target=shared, previewed=previewed))
                return before

            def committed(button, key, sequence, choices, undo):
                c.click(button)
                closed()
                current(key)
                saved = history()
                check_saved(saved, key, sequence, choices, undo)
                result.setdefault('commits', []).append(dict(button=button, active=key, order=saved['frameOrder'],
                    choice=saved['choice'], previous=saved['previousChoice']))

            c.start(configure=board)
            wait_for_workspace(c)
            c.resize(1110,780)
            pressed(c,'ImageDockButton')
            open_board(a)
            assert not c.info('ArtFaces')['enabled'] and 'ArtVersion3_2' not in c.req('interactive-rects')['bounds']
            check_saved(history(), a, order, legacy, previous)
            c.click('ArtLater0')
            before = refused('ArtVersion3_0', 'ArtVersion1_0')
            assert '第 2 张' in text('ArtFrame')
            # Unlock before cancelling. A stale pending version must not be committed on Cancel.
            assert c.req('dialog-choice','cancel')['result'] == 'None'
            current(a)
            assert doc.read_bytes() == before
            open_board(a)
            check_saved(history(), a, order, legacy, previous)
            assert '当前' in c.info('ArtVersion0_0')['accessibleName'] and not c.req('check','ArtLink')['isChecked']
            c.click('ArtLater0')
            assert c.req('check','ArtLink','toggle')['isChecked']
            c.click('ArtExport')
            until(lambda:'ArtExportPick0' in c.req('interactive-rects')['bounds'])
            assert not c.info('ArtExportPick2')['enabled'] and not c.info('ArtExportPick3')['enabled']
            pick('ImageBoardExportKind','video')
            assert not c.req('check','ArtExportPick1','toggle')['isChecked']
            apply()
            # Deny reading the chosen source only after the preview. Both native saves use fresh names.
            failed, target = root/'同名画组.zip', out/'同名画组.zip'
            lock = win32file.CreateFile(str(sources/(b+'.png')), win32con.GENERIC_READ, 0, None, win32con.OPEN_EXISTING, 0, None)
            try:
                assert run.drive_native_file_picker(c, failed, saving=True) == 'selected'
                until(lambda:'ArtExportNotice' in c.req('interactive-rects')['bounds'] and '未能导出' in text('ArtExportNotice'))
                result['rejected'] = text('ArtExportNotice')
                assert not failed.exists() or failed.stat().st_size == 0
                assert not list(root.glob('.*.tmp'))
                assert c.req('selected','ImageBoardExportKind')['id'] == 'video'
                assert c.req('check','ArtExportPick0')['isChecked'] and not c.req('check','ArtExportPick1')['isChecked']
            finally:
                lock.Close()
            apply()
            assert run.drive_native_file_picker(c, target, saving=True) == 'selected'
            until(lambda:'ArtExport' in c.req('interactive-rects')['bounds'])
            assert c.req('check','ArtLink')['isChecked'] and '当前' in c.info('ArtVersion1_0')['accessibleName']
            assert not failed.exists() or failed.stat().st_size == 0
            assert not list(out.glob('.*.tmp'))
            c.req('dialog-choice','cancel')
            result['saved'] = run.wait_value(c,'ImageStatus',f'已导出画组副本：{target}',seconds=15)
            with zipfile.ZipFile(target) as archive:
                assert archive.namelist() == ['frame-001.png'] and archive.read('frame-001.png') == originals[b]
            c.select('ImageHistory', b)
            current(b)
            normal_close(c)
            c = app()
            enter()
            current(b)
            check_saved(history(), b, order, legacy, previous)
            c.select('ImageHistory', foreign)
            open_board(foreign)
            assert not c.info('ArtAdopt')['enabled'] and c.info('ArtUndoChoice')['enabled']
            assert c.info('ArtFaces')['enabled'] and 'ArtVersion0_2' not in c.req('interactive-rects')['bounds']
            c.req('dialog-choice','cancel')
            c.select('ImageHistory', a)
            open_board(a)
            c.click('ArtLater0')
            refused('PrimaryButton', 'ArtVersion1_0')
            # The old bare key still orders B. All edits below must stay scoped to A.
            committed('PrimaryButton', a, [shared,b,a,old,scoped], legacy, previous)
            open_board(a)
            c.click('ArtEarlier3')
            refused('ArtVersion2_0', 'ArtVersion1_0')
            committed('ArtVersion2_0', shared, [shared,b,a,scoped,old], legacy, previous)
            open_board(shared)
            assert c.info('ArtAdopt')['enabled'] and not c.info('ArtUndoChoice')['enabled']
            c.click('ArtEarlier2')
            refused('ArtAdopt', 'ArtVersion1_0')
            assert '第 2 张' in text('ArtFrame')
            chosen = {**legacy, scoped: shared}
            moved = [shared,b,scoped,a,old]
            committed('ArtAdopt', shared, moved, chosen, previous)
            open_board(shared)
            assert not c.info('ArtAdopt')['enabled'] and not c.info('ArtUndoChoice')['enabled']
            committed('ArtVersion1_1', alternate, moved, chosen, previous)
            open_board(alternate)
            assert c.info('ArtAdopt')['enabled'] and not c.info('ArtUndoChoice')['enabled']
            committed('ArtAdopt', alternate, moved, {**legacy, scoped: alternate}, {**previous, scoped: shared})
            # The source became unreadable after the move. Unlock before Cancel to expose any replay.
            before = locked_undo(previewed=True)
            assert c.req('dialog-choice','cancel')['result'] == 'None'
            current(alternate)
            assert doc.read_bytes() == before
            open_board(alternate)
            assert not c.info('ArtAdopt')['enabled'] and c.info('ArtUndoChoice')['enabled']
            c.click('ArtEarlier1')
            before = refused('ArtUndoChoice', 'ArtVersion0_1')
            assert c.req('dialog-choice','cancel')['result'] == 'None'
            current(alternate)
            assert doc.read_bytes() == before
            # No initial thumbnail. Retry in this board, first with history locked, then without either lock.
            locked_undo(previewed=False)
            refused('ArtUndoChoice', 'ArtVersion0_1', retry=True)
            final_order = [shared,scoped,b,a,old]
            restored = {**previous, scoped: alternate}
            committed('ArtUndoChoice', shared, final_order, chosen, restored)

            # Reopen the restored choice and export its actual pixels ahead of its neighbour.
            normal_close(c)
            c = app()
            enter()
            open_board(shared)
            check_saved(history(), shared, final_order, chosen, restored)
            assert not c.info('ArtAdopt')['enabled'] and c.info('ArtUndoChoice')['enabled']
            assert not c.info('ArtFaces')['enabled'] and ' · 选用 · 当前' in c.info('ArtVersion0_0')['accessibleName']
            c.click('ArtExport')
            until(lambda:'ArtExportPick0' in c.req('interactive-rects')['bounds'])
            assert c.req('check','ArtExportPick0')['isChecked'] and c.req('check','ArtExportPick1')['isChecked']
            assert not c.req('check','ArtExportPick2','toggle')['isChecked'] and not c.info('ArtExportPick3')['enabled']
            pick('ImageBoardExportKind','video')
            apply()
            restored_zip = out/'撤回后同格.zip'
            assert run.drive_native_file_picker(c, restored_zip, saving=True) == 'selected'
            until(lambda:'ArtExport' in c.req('interactive-rects')['bounds'])
            c.req('dialog-choice','cancel')
            run.wait_value(c,'ImageStatus',f'已导出画组副本：{restored_zip}',seconds=15)
            with zipfile.ZipFile(restored_zip) as archive:
                assert archive.namelist() == ['frame-001.png','frame-002.png']
                assert archive.read('frame-001.png') == originals[shared]
                assert archive.read('frame-002.png') == originals[b]
            c.select('ImageHistory', foreign)
            open_board(foreign)
            check_saved(history(), foreign, final_order, chosen, restored)
            assert not c.info('ArtAdopt')['enabled'] and c.info('ArtUndoChoice')['enabled']
            assert c.info('ArtFaces')['enabled'] and ' · 选用 · 当前' in c.info('ArtVersion0_0')['accessibleName']
            assert 'ArtVersion0_2' not in c.req('interactive-rects')['bounds']
            c.req('dialog-choice','cancel')
            assert all((sources/(key+'.png')).read_bytes() == content for key, content in originals.items())
            assert all((assets/(digest+'.png')).read_bytes() == content for digest, content in asset_bytes.items())
            assert not (root/'received.jsonl').exists()
            result.update(exported=b, reopened=order, originalsKept=True, independentChoices=[shared,foreign],
                          restoredZip=[shared,b], attachmentsKept=list(attachments), cancelledSwitchKeptOrder=True)
            return
        if section in ('large','compact'):
            large=section=='large'
            def configure_view(directory):
                run.put(data/'appearance.json',dict(PaletteId='folio',ArtworkId='folio',IconId='folio'))
                run.put(data/'reading-layout.json',dict(NavigationDock='top' if large else 'left',
                    UiFontSize=22 if large else 16,InputFontSize=24 if large else 16,CompactDensity=not large,
                    InterfaceMotion=False,Workspaces=dict(VideoVisible=False,RecentCount=3)))
                if large: (data/'ui-language.txt').write_text('en-US',encoding='utf-8')
            c.start(configure=configure_view)
            wait_for_workspace(c)
            result['dpi']=c.dpi
            c.resize(1110,780)
            pressed(c,'ImageDockButton')
            result['firstFocus']=c.req('focused')
            assert result['firstFocus']['id']=='ImagePrompt',result['firstFocus']
            # Route actual WM_CHAR to this private window without setting focus.
            c.window_text('灯A')
            run.wait_value(c,'ImagePrompt','灯A')
            c.window_key(run.con.VK_BACK)
            run.wait_value(c,'ImagePrompt','灯')
            result['firstInput']=text('ImagePrompt')
            def capture(key, actions):
                c.shot(out/(key+'.png'))
                view=c.req('rects')
                assert 'VideoModeItem' not in view['bounds'] and 'ImageToVideo' not in view['bounds']
                result[key]=dict(width=view['width'],height=view['height'],focus=c.req('focused'),actions={})
                for name in actions:
                    r=view['bounds'][name]
                    x,y=r['x']+r['w']/2,r['y']+r['h']/2
                    result[key]['actions'][name]=r
                    assert x>0 and y>0 and r['x']+r['w']<=view['width']+1 and r['y']+r['h']<=view['height']+1,(key,name,r)
                    assert c.req('hit-test-point',name,f'{x:.3f},{y:.3f}')['ownsFirst'],(key,name,r)
            entry=['ImagePrompt','ImageGuide','ImageParameters','ImageSubmit','ExpandImagePrompt']
            c.set_value('ImagePrompt','A blue doorway, evening light in a bookshop' if large else '书店蓝色门框，门后暖光')
            capture('start',entry)
            choices()
            pick('ImageBatchCount','2')
            dialog('parameters')
            apply()
            c.resize(470,690)
            capture('small',entry)
            pressed(c,'ImageGuide')
            c.set_value('ImageKeep','Door' if large else '门框')
            dialog('guide')
            c.req('dialog-choice','cancel')
            pressed(c,'ImageSubmit')
            until(lambda:landed(2) and 'ImageOpen' in c.req('rects')['bounds'],16)
            settled('ImageActions')
            capture('small-result',entry+['ImageOpen','ImageActions'])
            pressed(c,'ImageActions')
            assert c.info('ImageCompactExport')['enabled']
            assert 'ImageCompactVideo' not in c.req('interactive-rects')['bounds']
            c.click('ImageCompactCompare')
            until(lambda:'ImageComparePreview' in c.req('rects')['bounds'])
            capture('small-compare',['ImageCompareChoice','ImageActions'])
            pressed(c,'ImageActions')
            pressed(c,'ImageActions')
            c.click('ImageCompactExport')
            until(lambda:c.req('dialog-primary-enabled')['enabled'])
            dialog('small-export')
            c.req('dialog-choice','cancel')
            c.resize(1180,860)
            settled('ImageFork')
            capture('result',entry+['ImageFork','ImageCompare','ImageExport','ImageOpen','ImageActions'])
            if large:
                shown=active()['id']
                pressed(c,'NewSessionButton')
                until(lambda:'RecentImageThumbnail' in c.req('rects')['bounds'])
                capture('recent',['ResumeRecentChat'])
                pressed(c,'ResumeRecentChat')
                until(lambda:active()['id']==shown and 'ImageOpen' in c.req('rects')['bounds'])
                pressed(c,'ChatModeItem')
                assert 'RecentImageThumbnail' not in c.req('rects')['bounds']
            else:
                previous=active()['id']
                submitted=active()['prompt']
                pressed(c,'NewSessionButton')
                assert c.req('focused')['id']=='ImagePrompt'
                c.window_text('给下一张')
                run.wait_value(c,'ImagePrompt','给下一张')
                until(lambda:active()['draft']=='给下一张')
                saved=active()['id']
                c.window_key(run.con.VK_UP)
                run.wait_value(c,'ImagePrompt',submitted)
                c.window_key(run.con.VK_DOWN)
                run.wait_value(c,'ImagePrompt','给下一张')
                c.window_key(run.con.VK_UP)
                run.wait_value(c,'ImagePrompt',submitted)
                c.select('ImageHistory',previous)
                until(lambda:active()['id']==previous and 'ImageOpen' in c.req('rects')['bounds'])
                c.select('ImageHistory',saved)
                run.wait_value(c,'ImagePrompt','给下一张')
                assert active()['draft']=='给下一张'
                result['history']=dict(submitted=submitted,restored=active()['draft'])
            assert len(jobs())==2 and not any(s.get('firstFramePath') for s in (run.get(data/'video-sessions.json')['sessions']
                if (data/'video-sessions.json').exists() else []))
            return
        if section == 'running':
            enter()
            choices()
            pick('ImageBatchCount','2')
            apply()
            (root/'mode.txt').write_text('hold-1')
            c.set_value('ImagePrompt',prompt)
            pressed(c,'ImageSubmit')
            until(lambda:'正在等待' in text('ImageStatus'))
            pressed(c,'NewSessionButton')
            c.set_value('ImagePrompt','切走后单独保留的文字')
            until(lambda:active()['draft']=='切走后单独保留的文字')
            parked = active()['id']
            (root/'mode.txt').write_text('hold-2')
            (root/'resume-1').touch()
            until(lambda:len(jobs())==2)
            result['current']=Path(jobs()[1]['output']).stem
            assert active()['id']==parked
            pressed(c,'ReturnRunningButton')
            result['afterOneClick']=active()['id']
            matched = active()['id']==result['current'] and '2/2' in text('ImageStatus')
            (root/'resume-2').touch()
            until(lambda:landed(3))
            assert matched,result
            c.select('ImageHistory',parked)
            assert text('ImagePrompt')=='切走后单独保留的文字'
            return
        if section in ('unconfirmed','removed'):
            from image_single_file_export import _dialog
            enter()
            def issue(description, n):
                c.set_value('ImagePrompt',description)
                pressed(c,'ImageSubmit')
                until(lambda:landed(n) and 'ImageOpen' in c.req('rects')['bounds'])
                settled('ImageGuide')
                return Path(jobs()[-1]['output'])
            def copy():
                pressed(c,'ImageExport')
                until(lambda:c.req('dialog-primary-enabled')['enabled'])
                c.req('dialog-choice','primary')
            if section=='unconfirmed':
                (root/'mode.txt').write_text('exit')
                path=issue('异常退出后留下的图片',1)
                assert '未确认' in text('ImageStatus') and active()['state']=='Failed'
                result['preview']=hashlib.sha256(path.read_bytes()).hexdigest()
                pressed(c,'ImageGuide')
                c.click('ImageCurrentReference')
                until(lambda:'#3E8F76' in text('ImageGuidePreview'))
                c.req('dialog-choice','cancel')
                Image.new('RGB',(1024,1024),'#fbad52').save(path)
                result['replacement']=hashlib.sha256(path.read_bytes()).hexdigest()
                pressed(c,'ImageGuide')
                c.click('ImageCurrentReference')
                until(lambda:c.info('ImageCurrentReference')['enabled'])
                result['afterReplacement'] = text('ImageGuidePreview')
                assert '无法读取' in text('ImageReferenceStatus') and '#FBAD52' not in result['afterReplacement'],result
                c.req('dialog-choice','cancel')
                pressed(c,'ImageExport')
                until(lambda:'预览失败' in text('ImageCopySize'))
                assert not c.req('dialog-primary-enabled')['enabled']
                c.req('dialog-choice','cancel')
                pressed(c,'ImageToVideo')
                until(lambda:'已变化' in text('ImageStatus') or '发生变化' in text('ImageStatus') or '已移走' in text('ImageStatus'))
                assert not (data/'video-sessions.json').exists() or not any(
                    s.get('firstFramePath')==str(path) for s in run.get(data/'video-sessions.json')['sessions'])
                assert len(jobs())==1
                return
            path=issue('视频仍会用的原图',1)
            assert path.resolve().parent==(data/'generated-images').resolve()
            first=active()['id']
            stamp=hashlib.sha256(path.read_bytes()).hexdigest()
            pressed(c,'ImageToVideo')
            until(lambda:'VideoPromptInput' in c.req('rects')['bounds'])
            assert any(s.get('firstFramePath')==str(path) for s in run.get(data/'video-sessions.json')['sessions'])
            pressed(c,'ImageDockButton')
            pressed(c,'NewSessionButton')
            Image.new('RGB',(1024,1024),'#fbad52').save(root/'sample.png')
            b=issue('另一个作品',2)
            c.select('ImageHistory',first)
            until(lambda:active()['id']==first)
            pressed(c,'DeleteImageSessionButton')
            c.req('dialog-choice','primary')
            until(lambda:active()['id']==b.stem and len(history()['sessions'])==1 and 'ImageOpen' in c.req('rects')['bounds'])
            assert path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==stamp
            video=run.get(data/'video-sessions.json')
            result['removedOriginal']=stamp
            # Even a private desktop shares Windows' overwrite sound. Check the
            # existing video source directly, then use fresh names for both UI saves.
            from uuid import uuid4
            external=out/path.name
            result['originalProtected']=c.req('image-original-path',str(path))['isOriginal']
            result['externalProtected']=c.req('image-original-path',str(external))['isOriginal']
            assert result['originalProtected'] and not result['externalProtected'],result
            def save_new(destination):
                if destination.exists():
                    raise FileExistsError(destination)
                copy()
                _dialog(c,destination,saving=True)
            reserved=path.with_name(uuid4().hex+'.png')
            result['reservedName']=reserved.name
            save_new(reserved)
            until(lambda:'导出' in text('ImageStatus'))
            result['afterAttempt']=hashlib.sha256(path.read_bytes()).hexdigest()
            result['guardStatus']=text('ImageStatus')
            assert result['afterAttempt']==stamp and '保留' in result['guardStatus'],result
            save_new(external)
            until(lambda:'已导出副本' in text('ImageStatus') and external.is_file())
            with Image.open(external) as alternate:
                assert alternate.convert('RGB').getpixel((512,512))==(251,173,82)
            assert hashlib.sha256(path.read_bytes()).hexdigest()==stamp and len(jobs())==2
            # Only replace a private fixture after the app has exited. The test hook
            # captures an unexpected job before it can start any video service.
            normal_close(c)
            original=path.read_bytes()
            assert original!=b.read_bytes()
            try:
                shutil.copyfile(b,path)
                c=app()
                c.start()
                wait_for_workspace(c)
                c.resize(1110,780)
                c.click('VideoModeItem')
                until(lambda:'VideoPromptInput' in c.req('rects')['bounds'])
                c.set_value('VideoPromptInput','白云缓缓飘动。')
                c.popup_select('VideoConditioningMode','FirstLastFrame')
                def transferred():
                    doc=run.get(data/'video-sessions.json')
                    assert doc['activeId']==video['activeId']
                    return next(s for s in doc['sessions'] if s['id']==doc['activeId'])
                def pick_frame(slot, choice):
                    c.req('video-pick-frame','Pick'+slot+'FrameButton',json.dumps(dict(path=choice)))
                manual=root/'manual-opening.png'
                Image.new('RGB',(1024,1024),'#23517a').save(manual)
                manual_hash=hashlib.sha256(manual.read_bytes()).hexdigest()
                ending_hash=hashlib.sha256(b.read_bytes()).hexdigest()
                assert len({stamp,manual_hash,ending_hash})==3
                pick_frame('Last',str(path))
                until(lambda:transferred().get('lastFramePath')==str(path))
                hold=c.req('hold-video-submission')
                if not hold['armed'] or not hold['idle']:
                    raise AssertionError(hold)
                observed=root/'video-request-observed.json'
                c.click('StartVideoButton')
                until(lambda:observed.exists() or '内容已变' in text('VideoJobStatus'))
                assert not observed.exists(), 'A manual ending unlocked the transferred opening'
                result['replacedFrame']=text('VideoJobStatus')
                assert path.name in result['replacedFrame'] and not transferred().get('activeJob')
                pick_frame('First',None)
                proof=transferred().get('transferredImages')
                # The paths stay identical across the swap. A late picker cannot replace
                # the verified image that has just moved into its destination slot.
                c.req('video-pick-frame','PickLastFrameButton','{}')
                c.click('SwapVideoFramesButton')
                c.req('video-return-frame','',str(manual))
                swapped=transferred()
                c.click('SwapVideoFramesButton')
                pick_frame('First',str(manual))
                until(lambda:transferred().get('firstFramePath')==str(manual))
                assert transferred()['lastFramePath']==str(path)
                c.click('StartVideoButton')
                until(observed.is_file)
                queued=run.get(observed)
                assert queued['sessionId']==video['activeId']
                assert [queued['media'][field] for field in ('firstFramePath','lastFramePath')]==[str(manual),str(path)]
                assert queued['origin']['mediaHashes']=={str(manual):manual_hash,str(path):ending_hash}
                assert proof=={'firstFrame':stamp} and swapped.get('transferredImages')=={'lastFrame':stamp}
                assert swapped['firstFramePath']==swapped['lastFramePath']==str(path)
                assert not transferred().get('transferredImages')
                result['confirmedFrame']=queued['origin']['mediaHashes']
                result['swappedFrame']=swapped['transferredImages']
                c.click('CancelVideoButton')
            finally:
                if c.process or int(c.desk): c.stop()
                path.write_bytes(original)
            return
        if section in ('transfer','flow'):
            from chat_continuity import session, find, wait_json
            from chat_reference import read
            from product_transfer import configure
            first = '书店的蓝色门框。'
            last = '一盏灯从门后透出微光。'
            reply = '前文不要。' + first + '这段保留给原文。' + last + '后文不要。'
            chat = data/'sessions.json'
            original='123456789abc4def123456789abcdef0'
            def setup(directory):
                chats, _, _ = configure(directory)
                chats[0] = session("A",['改写书店场景。',reply],draftInput='聊天中的未发草稿')
                run.put(chat,dict(version=1,activeId='A',sessions=chats))
                run.put(data/'image-sessions.json',dict(activeId=original,sessions=[dict(id=original,draft='不要替换这张图的草稿')]))
            c.start(configure=setup)
            wait_for_workspace(c)
            result['dpi']=c.dpi
            c.resize(1110,780)
            c.shot(out/'reply.png')
            pressed(c,'SendReplyToImage')
            until(lambda:active()['id']!=original and text('ImagePrompt')==reply)
            assert active()['state']=='Draft' and active()['chatSource']['excerpt']==reply
            assert active()['chatSource']['sessionId']=='A' and active()['chatSource']['row']==1
            r=active()['id']
            c.set_value('ImagePrompt','尚未提交的图稿')
            pressed(c,'ImageActions')
            until(lambda:c.req('selected','SessionPicker')['id']=='A')
            def select_passage(part,action):
                assert c.req('select-rich-range','',part)['selected']==part
                until(lambda:action in c.req('interactive-rects')['bounds'])
                if action=='SendSelectedTextToImage': c.shot(out/'selected.png')
                c.click(action)
            select_passage(first,'SendSelectedTextToImage')
            until(lambda:active()['draft']==first and text('ImagePrompt')==first)
            assert active()['chatSource']['excerpt']==first and active()['id']!=r
            assert any(s['id']==r and s['draft']=='尚未提交的图稿' for s in history()['sessions'])
            if section=='flow':
                from image_single_file_export import _dialog
                def bounds():
                    return c.req('rects')['bounds']
                def no_submit():
                    return not (root/'received.jsonl').exists() and not (root/'chat-request-body.json').exists()
                def same(s):
                    return s.replace('\r\n','\n').replace('\r','\n')
                before=history()['preferences']
                pressed(c,'ImageGuide')
                c.click('ImagePickReference')
                _dialog(c,root/'stripe.png')
                until(lambda:'#FBAD52' in text('ImageGuidePreview'))
                c.set_value('ImageKeep','门把手')
                actual=text('ImageGuidePreview')
                assert first in actual and last not in actual and '后文' not in actual
                apply()
                choices()
                pick('ImageBatchCount','3')
                assert not c.req('check','ImageRememberSettings')['isChecked']
                c.req('check','ImageRandom','toggle')
                c.set_value('ImageSeed','2147483647')
                apply()
                assert no_submit() and history()['preferences']==before
                pressed(c,'ImageSubmit')
                until(lambda:len([s for s in history()['sessions'] if s['state']=='Completed'])==3,18)
                assert len(jobs())==3 and all(same(j['prompt'])==same(actual) for j in jobs())
                assert [j['seed'] for j in jobs()]==[2147483647,0,1]
                first_id, mid, end = [Path(j['output']).stem for j in jobs()]
                until(lambda:'ImageSibling_'+mid in bounds())
                pressed(c,'ImageSibling_'+mid)
                until(lambda:'ImageOpen' in bounds() and active()['id']==mid)
                c.set_value('ImagePrompt','这张图的下一稿保留门框')
                pressed(c,'ImageCompare')
                pick('ImageCompareChoice',first_id)
                until(lambda:'2147483647' in text('ImageCompareCaption'))
                c.shot(out/'both.png')
                pressed(c,'ImageActions')
                pressed(c,'ImageFork')
                until(lambda:active()['state']=='Draft')
                fork=active()['id']
                assert active()['parentId']==mid and active()['draftSettings']['seed']==0
                assert same(active()['draft'])==same(actual)
                c.set_value('ImagePrompt','派生稿改成暮色')
                pressed(c,'ImageActions')
                until(lambda:active()['id']==mid and 'ImageOpen' in bounds())
                assert text('ImagePrompt')=='这张图的下一稿保留门框'
                pressed(c,'ImageExport')
                until(lambda:c.req('dialog-primary-enabled')['enabled'])
                pick('ImageCopyAspect','1:1')
                until(lambda:'720 × 720' in text('ImageCopySize') and c.req('dialog-primary-enabled')['enabled'])
                c.req('dialog-choice','primary')
                _dialog(c,out/'flow.png',saving=True)
                until(lambda:'flow.png' in text('ImageStatus'))
                with Image.open(out/'flow.png') as im:
                    assert im.size==(720,720) and im.convert('RGB').getpixel((160,160))==(251,173,82)
                pressed(c,'ImageToVideo')
                video=lambda:run.get(data/'video-sessions.json')
                until(lambda:'VideoPromptInput' in bounds() and video()['activeId']!='old-video')
                frame=Path(jobs()[1]['output'])
                vid=video()['activeId']
                def verify_kept():
                    assert video()['activeId']==vid and next(s for s in video()['sessions'] if s['id']==vid)['firstFramePath']==str(frame)
                    assert next(s for s in video()['sessions'] if s['id']=='old-video')['draftPrompt']=='原视频稿不可被替换'
                    assert find(run.get(chat))['draftInput']=='聊天中的未发草稿'
                    by_id={s['id']:s for s in history()['sessions']}
                    assert by_id[original]['draft']=='不要替换这张图的草稿' and by_id[r]['draft']=='尚未提交的图稿'
                    assert by_id[fork]['draft']=='派生稿改成暮色' and by_id[mid]['draft']=='这张图的下一稿保留门框'
                    assert by_id[mid]['chatSource']['excerpt']==first and by_id[fork]['parentId']==mid
                    digest=hashlib.sha256(frame.read_bytes()).hexdigest()
                    assert by_id[mid]['result']['sha256']==digest
                    assert next(s for s in video()['sessions'] if s['id']==vid).get('transferredImages')=={'firstFrame':digest}
                    assert history()['preferences']==before and len(jobs())==3 and not (root/'chat-request-body.json').exists()
                verify_kept()
                c.shot(out/'video.png')
                normal_close(c)
                c=app()
                enter()
                until(lambda:active()['id']==mid and 'ImageOpen' in bounds())
                verify_kept()
                pressed(c,'ImageActions')
                c.click('ImageChatSource')
                until(lambda:c.req('selected','SessionPicker')['id']=='A' and 'MessageInput' in bounds())
                assert text('MessageInput')=='聊天中的未发草稿'
                result['continuity']=dict(images=history(),video=video(),sent=jobs(),restoredChat=True,priorPreferences=before)
                return
            c.resize(460,650)
            c.shot(out/'from-chat.png')
            pressed(c,'ImageActions')
            c.resize(1110,780)
            until(lambda:c.req('selected','SessionPicker')['id']=='A')
            for i,part in enumerate((first,last),1):
                select_passage(part,'AddSelectedTextToManuscript')
                wait_json(chat,lambda d:len(find(d).get('manuscript',{}).get('parts',[]))==i)
            c.click('ReviewManuscript')
            read(c,'ManuscriptBody',first)
            dialog('manuscript')
            c.click('CreateImageDraftFromManuscript')
            until(lambda:len(history()['sessions'])==4 and 'ImagePrompt' in c.req('rects')['bounds'])
            norm=lambda s:s.replace('\r\n','\n').replace('\r','\n')
            assert norm(text('ImagePrompt'))==first+'\n\n'+last,repr(text('ImagePrompt'))
            assert active()['chatSource']['excerpt']==first and active()['chatSource']['additional'][0]['excerpt']==last
            assert any(s['id']==original and s['draft']=='不要替换这张图的草稿' for s in history()['sessions'])
            assert find(run.get(chat))['draftInput']=='聊天中的未发草稿'
            result['transfers']=history()['sessions']
            normal_close(c)
            c=app()
            enter()
            assert norm(text('ImagePrompt'))==first+'\n\n'+last
            pressed(c,'ImageActions')
            until(lambda:c.req('selected','SessionPicker')['id']=='A')
            assert not (root/'received.jsonl').exists() and not (root/'chat-request-body.json').exists()
            assert run.get(data/'video-sessions.json')['sessions'][0]['draftPrompt']=='原视频稿不可被替换'
            return
        enter()
        result['dpi'] = c.dpi
        if section == 'defaults':
            choices()
            pick('ImageAspectPreset','9:16')
            assert not c.req('check','ImageRememberSettings')['isChecked']
            assert c.req('check','ImageRememberSettings','toggle')['isChecked']
            apply()
            c.set_value('ImagePrompt','原始竖图')
            pressed(c,'ImageSubmit')
            until(lambda:landed(1) and 'ImageOpen' in c.req('rects')['bounds'])
            source=active()['id']
            assert history()['preferences']['width']==720
            pressed(c,'NewSessionButton')
            choices()
            pick('ImageAspectPreset','1:1')
            assert c.req('check','ImageRememberSettings','toggle')['isChecked']
            apply()
            square=history()['preferences']
            assert square['width']==square['height']==1024
            c.set_value('ImagePrompt','方形草稿')
            until(lambda:active()['draft']=='方形草稿')
            parked=active()['id']
            c.select('ImageHistory',source)
            settled('ImageSubmit')
            assert active()['draftSettings']['width']==720
            c.set_value('ImagePrompt','从旧图另做一张')
            pressed(c,'ImageSubmit')
            until(lambda:landed(3) and 'ImageOpen' in c.req('rects')['bounds'])
            assert len(jobs())==2 and jobs()[-1]['width']==720 and jobs()[-1]['height']==1280
            pressed(c,'NewSessionButton')
            result['defaults']=dict(before=square,after=history()['preferences'],newDraft=active()['draftSettings'],actual=jobs()[-1])
            assert active()['draftSettings']==square and history()['preferences']==square,result['defaults']
            assert next(s for s in history()['sessions'] if s['id']==parked)['draft']=='方形草稿'
            # Editing the stale parameters is local unless the checkbox is selected again.
            c.select('ImageHistory',source)
            choices()
            assert not c.req('check','ImageRememberSettings')['isChecked']
            pick('ImageSamplingPreset','8')
            apply()
            assert history()['preferences']==square and active()['draftSettings']['steps']==8
            choices()
            assert c.req('check','ImageRememberSettings','toggle')['isChecked']
            pick('ImageBatchCount','3')
            apply()
            marked=history()['preferences']
            assert marked['width']==720 and marked['height']==1280 and marked['steps']==8
            normal_close(c)
            c=app()
            enter()
            pressed(c,'NewSessionButton')
            assert active()['draftSettings']==marked and active()['draftCount']==1
            assert len(jobs())==2
            result['defaults']['explicitAfterRestart']=marked
            return
        if section == 'reference':
            from image_single_file_export import _dialog
            c.set_value('ImagePrompt',prompt)
            until(lambda:(data/'image-sessions.json').exists() and active()['draft']==prompt)
            saved = history()
            def open_guide():
                pressed(c,'ImageGuide')
                until(lambda:c.info('ImagePickReference')['enabled'])
            def attach(path):
                c.click('ImagePickReference')
                _dialog(c,path)
            open_guide()
            assert not c.req('dialog-primary-enabled')['enabled']
            c.set_value('ImageKeep','浅色门框')
            c.set_value('ImageAvoid','路人')
            assert '浅色门框' in text('ImageGuidePreview') and '路人' in text('ImageGuidePreview')
            attach(root/'stripe.png')
            until(lambda:'#186E93' in text('ImageGuidePreview'))
            assert '720 × 1280' in text('ImageGuideSize') and '#FBAD52' in text('ImageGuidePreview')
            c.req('check','ImageUseColors','toggle')
            assert '#' not in text('ImageGuidePreview')
            c.req('check','ImageUseAspect','toggle')
            assert '1024 × 1024' in text('ImageGuideSize')
            c.req('dialog-choice','cancel')
            assert active()['draft']==prompt and history()['preferences']==saved['preferences']
            open_guide()
            (root/'invalid.png').write_bytes(b'not png')
            attach(root/'invalid.png')
            until(lambda:'无法读取' in text('ImageReferenceStatus'))
            assert not c.req('dialog-primary-enabled')['enabled']
            attach(root/'stripe.png')
            until(lambda:'#186E93' in text('ImageGuidePreview'))
            c.set_value('ImageKeep','浅色门框')
            c.set_value('ImageAvoid','路人')
            draft = text('ImageGuidePreview')
            assert draft.startswith(prompt) and '#A52439' in draft and '路人' in draft and '浅色门框' in draft
            dialog('reference')
            apply()
            norm=lambda s:s.replace('\r\n','\n').replace('\r','\n')
            until(lambda:norm(text('ImagePrompt'))==norm(draft))
            assert not (root/'received.jsonl').exists() and history()['preferences']==saved['preferences']
            assert active()['draftSettings']['width']==720 and active()['draftSettings']['height']==1280
            normal_close(c)
            c=app()
            enter()
            assert norm(text('ImagePrompt'))==norm(draft) and '720 × 1280' in text('ImageNext')
            pressed(c,'ImageSubmit')
            until(lambda:landed(1))
            assert active()['state']=='Completed' and len(jobs())==1 and norm(jobs()[0]['prompt'])==norm(draft)
            assert jobs()[0]['seed']==-1 and jobs()[0]['width']==720 and jobs()[0]['height']==1280
            assert set(jobs()[0])=={'prompt','output','width','height','cfg','steps','seed'}
            assert 'stripe.png' not in jobs()[0]['prompt'] and 'PRIVATE_WORKFLOW_MARKER' not in jobs()[0]['prompt']
            assert history()['preferences']==saved['preferences']
            until(lambda:'ImageOpen' in c.req('rects')['bounds'])
            settled('ImageGuide')
            open_guide()
            c.click('ImageCurrentReference')
            until(lambda:'#E4CF8B' in text('ImageGuidePreview'))
            c.req('dialog-choice','cancel')
            assert len(jobs())==1 and norm(text('ImagePrompt'))==norm(draft)
            result['reference']=dict(draft=draft,job=jobs()[0],defaults=history()['preferences'])
            return
        choices()
        pick('ImageAspectPreset','16:9')
        assert (text('ImageWidth'),text('ImageHeight')) == ('1280','720')
        c.click('ImageSwapDimensions')
        assert (text('ImageWidth'),text('ImageHeight')) == ('720','1280')
        pick('ImageBatchCount','3')
        pick('ImageSamplingPreset','35')
        assert (text('ImageSteps'),text('ImageCfg')) == ('35','5')
        pick('ImageSamplingPreset','8')
        assert (text('ImageSteps'),text('ImageCfg')) == ('8','1')
        c.req('check','ImageRandom','toggle')
        c.set_value('ImageSeed','2147483647')
        assert c.req('check','ImageRememberSettings','toggle')['isChecked']
        dialog('batch')
        apply()
        assert '×3' in c.info('ImageSubmit')['label']
        assert '3 张' in text('ImageNext') and active()['draftCount']==3
        c.set_value('ImagePrompt',prompt)
        pressed(c,'ImageSubmit')
        until(lambda:landed(3),12)
        until(lambda:'ImageOpen' in c.req('rects')['bounds'])
        sent = jobs()
        assert [x['seed'] for x in sent] == [2147483647,0,1],sent
        rows = sorted(history()['sessions'],key=lambda r:r['batchIndex'])
        for i,(row,job) in enumerate(zip(rows,sent,strict=True)):
            assert row['batchIndex']==i+1 and row['batchSize']==3 and row['batchId']==rows[0]['id']
            dest=data/'generated-images'/(row['id']+'.png')
            assert job==dict(prompt=prompt,width=720,height=1280,cfg=1,steps=8,seed=[2147483647,0,1][i],output=str(dest)),job
            assert row['state']=='Completed' and row['result']['seed']==job['seed']
            assert row['result']['sha256']==hashlib.sha256(dest.read_bytes()).hexdigest()
            assert row['draftCount']==1
        assert active()['id']==rows[-1]['id'] and '×3' not in c.info('ImageSubmit')['label']
        result['batch'] = dict(sent=sent, rows=rows)
        c.shot(out/'batch-results.png')
        if section in ('results','geometry'):
            first, middle, last = rows
            def visible(key):
                return key in c.req('rects')['bounds']
            until(lambda:visible('ImageSibling_'+middle['id']))
            pressed(c,'ImageSibling_'+middle['id'])
            until(lambda:active()['id']==middle['id'] and visible('ImageOpen'))
            if section=='geometry':
                from image_single_file_export import _dialog
                for name, actions, expected in [
                    ('flip-rotate',['Flip','Rotate'],[(165,36,57),(251,173,82)]),
                    ('rotate-flip',['Rotate','Flip'],[(251,173,82),(165,36,57)]),
                    ('rotate-jpeg',['Rotate'],[(24,110,147),(24,110,147)])]:
                    pressed(c,'ImageExport')
                    until(lambda:c.req('dialog-primary-enabled')['enabled'])
                    jpeg=name.endswith('jpeg')
                    if jpeg: pick('ImageCopyFormat','jpg')
                    for act in actions: c.click('ImageCopy'+act)
                    until(lambda:'1280 × 720' in text('ImageCopySize') and c.req('dialog-primary-enabled')['enabled'])
                    c.req('dialog-choice','primary')
                    target = out/(name + ('.jpg' if jpeg else '.png'))
                    _dialog(c,target,saving=True)
                    until(lambda:name in text('ImageStatus') and target.is_file() and target.stat().st_size>0)
                    with Image.open(target) as img:
                        assert img.size==(1280,720) and img.format==('JPEG' if jpeg else 'PNG')
                        actual = [img.convert('RGB').getpixel(pos) for pos in [(320,180),(960,540)]]
                        result[name]=dict(expected=expected,actual=actual)
                        assert 'parameters' not in img.info and b'PRIVATE_WORKFLOW_MARKER' not in target.read_bytes()
                for check in ('flip-rotate','rotate-flip','rotate-jpeg'):
                    obs=result[check]
                    assert all(max(abs(a-b) for a,b in zip(c1,c2))<5 for c1,c2 in zip(obs['actual'],obs['expected'])),obs
                assert len(jobs())==3 and hashlib.sha256(Path(jobs()[1]['output']).read_bytes()).hexdigest()==middle['result']['sha256']
                return
            c.set_value('ImagePrompt','原图上还没提交的下一稿')
            # Primary result actions precede borrowing and local repair.
            result_bounds = c.req('rects')['bounds']
            assert max(result_bounds[k]['y'] for k in ('ImageRevise','ImageContinue','ImageCompare','ImageExport')) < min(
                result_bounds[k]['y'] for k in ('ImageBorrow','ImageRepair')), result_bounds
            compact_actions = ('CompactImageRevise','CompactImageContinue','ImageCompactCompare','ImageCompactExport')
            pressed(c,'ImageActions')
            until(lambda:'ImageImportFile' in c.req('interactive-rects')['bounds'])
            assert not set(compact_actions).intersection(c.req('interactive-rects')['bounds'])
            c.window_key(run.con.VK_ESCAPE)
            until(lambda:'ImageImportFile' not in c.req('interactive-rects')['bounds'])
            pressed(c,'ImageCompare')
            pick('ImageCompareChoice',last['id'])
            until(lambda:'种子 1' in text('ImageCompareCaption'))
            def compare_pixel(filename):
                rect=c.req('rects')['bounds']['ImageComparePreview']
                c.shot(out/filename)
                pos=tuple(round((rect[k]+rect[l]/2)*c.dpi/96) for k,l in [('x','w'),('y','h')])
                with Image.open(out/filename) as img: return img.convert('RGB').getpixel(pos)
            assert compare_pixel('compare-last.png')==(228,207,139)
            pick('ImageCompareChoice',first['id'])
            until(lambda:'2147483647' in text('ImageCompareCaption'))
            assert active()['id']==middle['id'] and '种子 0' in text('ImageStatus')
            assert compare_pixel('compare.png')==(98,81,162)
            captured = c.req('selected-caption','ImageCompareChoice')['labels']
            bounds = c.req('rects')['bounds']
            left, right = bounds['ImagePreview'], bounds['ImageComparePreview']
            result['compare']=dict(caption=captured,left=left,right=right)
            assert any('雨后书店' in l['text'] and 'SessionPickerItem' not in l['text'] for l in captured),captured
            assert all(abs(left[k]-right[k])<2 for k in ('w','h','y')), (left,right)
            pressed(c,'ImageActions')
            assert not visible('ImageCompareHost')
            pressed(c,'ImageExport')
            until(lambda:c.req('dialog-primary-enabled')['enabled'])
            pick('ImageCopyAspect','1:1')
            pick('ImageCopyScale','50')
            until(lambda:'360 × 360' in text('ImageCopySize') and c.req('dialog-primary-enabled')['enabled'])
            dialog('copy-preview')
            c.req('dialog-choice','cancel')
            assert len(jobs()) == 3 and active()['id']==middle['id']
            pressed(c,'ImageExport')
            until(lambda:c.req('dialog-primary-enabled')['enabled'])
            pick('ImageCopyAspect','1:1')
            pick('ImageCopyScale','50')
            c.click('ImageCopyFlip')
            until(lambda:'360 × 360' in text('ImageCopySize') and c.req('dialog-primary-enabled')['enabled'])
            c.req('dialog-choice','primary')
            save=out/'export.png'
            from image_single_file_export import _dialog
            _dialog(c,save,saving=True)
            until(lambda:save.is_file())
            result['atPickerReturn'] = save.stat().st_size
            until(lambda:'导出' in text('ImageStatus'), 8)
            result['saveStatus'] = text('ImageStatus')
            assert '已导出副本' in result['saveStatus'] and save.stat().st_size>0, result['saveStatus']
            with Image.open(save) as copied:
                assert copied.size==(360,360) and 'parameters' not in copied.info
                assert copied.convert('RGB').getpixel((270,90))==(251,173,82)
                assert copied.convert('RGB').getpixel((90,270))==(165,36,57)
            src=Path(sent[1]['output'])
            assert hashlib.sha256(src.read_bytes()).hexdigest()==middle['result']['sha256']
            assert b'PRIVATE_WORKFLOW_MARKER' in src.read_bytes() and b'PRIVATE_WORKFLOW_MARKER' not in save.read_bytes()
            result['copy']=dict(path=str(save),size=[360,360],flipped=True,sourceUnchanged=True)
            pressed(c,'ImageFork')
            until(lambda:active()['state']=='Draft')
            assert active()['draft']==prompt and active()['parentId']==middle['id']
            assert active()['draftSettings']['seed']==0 and active()['draftCount']==1
            assert history()['preferences']['seed']==2147483647 and len(jobs())==3
            result['fork']=active()
            c.set_value('ImagePrompt','保留派生稿')
            pressed(c,'ImageActions')
            until(lambda:active()['id']==middle['id'] and visible('ImageOpen'))
            assert text('ImagePrompt')=='原图上还没提交的下一稿'
            c.resize(460,650)
            c.shot(out/'narrow.png')
            assert not visible('ImageInspector')
            pressed(c,'ImageActions')
            for key in [*compact_actions,'ImageCompactFork','ImageCompactVideo','ImageCopyPrompt']:
                assert c.info(key)['enabled']
            result['narrowActions'] = list(compact_actions)
            c.click('ImageCompactVideo')
            videos = lambda:run.get(data/'video-sessions.json')
            until(lambda:(data/'video-sessions.json').exists() and any(s.get('firstFramePath')==str(src) for s in videos()['sessions']))
            video=next(s for s in videos()['sessions'] if s.get('firstFramePath')==str(src))
            assert video['conditioningMode']=='first_frame' and not video.get('lastOutputPath')
            assert not video.get('draftPrompt') and not video.get('lastPrompt') and not video.get('versions')
            result['video']=video
            c.resize(1110,780)
            c.shot(out/'to-video.png')
            normal_close(c)
            c=app()
            enter()
            until(lambda:visible('ImageOpen'))
            assert active()['id']==middle['id'] and text('ImagePrompt')=='原图上还没提交的下一稿'
            assert any(s['id']==result['fork']['id'] and s['draft']=='保留派生稿' for s in history()['sessions'])
            assert len(jobs())==3
            assert any(s.get('firstFramePath')==str(src) and s['id']==video['id'] for s in videos()['sessions'])
            result['reopened']=active()
        if section == 'batch':
            (root/'mode.txt').write_text('stop-5')
            choices()
            pick('ImageBatchCount','3')
            apply()
            pressed(c,'ImageSubmit')
            until(lambda:landed(5),12)
            assert len(jobs()) == 5 and active()['state']=='Failed' and len(history()['sessions']) == 5
            result['stoppedOnFailure']=active()
            (root/'mode.txt').write_text('hold-7')
            choices()
            pick('ImageBatchCount','3')
            apply()
            pressed(c,'ImageSubmit')
            until(lambda:len(jobs())==7 and '正在等待' in text('ImageStatus'))
            assert '2/3' in text('ImageStatus') and '取消' in c.info('ImageSubmit')['label']
            pressed(c,'ImageSubmit')
            until(lambda:landed(7))
            assert len(jobs()) == 7 and active()['state']=='Cancelled'
            result['stoppedOnCancel']=active()
            (root/'mode.txt').write_text('hold-8')
            choices()
            pick('ImageBatchCount','2')
            apply()
            pressed(c,'ImageSubmit')
            until(lambda:len(jobs())==8 and '正在等待' in text('ImageStatus'))
            pressed(c,'NewSessionButton')
            parked=active()['id']
            c.set_value('ImagePrompt','切走后还在写的草稿')
            (root/'resume').touch()
            until(lambda:landed(10))
            assert len(jobs())==9 and active()['id']==parked and text('ImagePrompt')=='切走后还在写的草稿'
            result['parked']=active()
            normal_close(c)
            c=app()
            enter()
            assert active()['id']==parked and text('ImagePrompt')=='切走后还在写的草稿' and len(jobs())==9
            result['reopened']=active()
    finally:
        if c.process or int(c.desk): c.stop()


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--exe',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--section',choices=['batch','results','only-image','navigation','recent','recent-order','reference','transfer','unconfirmed','removed','running','geometry','flow','large','compact','defaults','local-mask','retained-canvas','board_export'],default='batch')
    a=parser.parse_args()
    a.out=a.out.resolve()
    a.out.mkdir(parents=True,exist_ok=False)
    dll=a.exe.with_suffix('.dll')
    result=dict(exe=str(a.exe),section=a.section,dllSha256=hashlib.sha256(dll.read_bytes()).hexdigest(),inference=False,passed=False)
    try:
        with tempfile.TemporaryDirectory(dir=a.out) as temp:
            verify(a.exe.resolve(),a.out,Path(temp),result,a.section)
        result['passed']=True
    except Exception:
        result['error']=traceback.format_exc()
        raise
    finally:
        run.put(a.out/'receipt.json',result)
