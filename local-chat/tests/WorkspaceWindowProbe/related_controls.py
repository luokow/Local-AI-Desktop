"""Discover comparable controls from actual windows, independently of the change ledger."""
from collections import defaultdict
from statistics import median
from pathlib import Path
import tempfile
import time

import geometry


def require_scope(ledger):
    pairs = ledger.get('paired_surfaces')
    if not isinstance(pairs, list) or not pairs or any(
            not isinstance(p, dict) or
            not all(isinstance(p.get(k), str) and p[k].strip() for k in ('left', 'right')) or
            p['left'].strip() == p['right'].strip() or
            not all(isinstance(p.get(k), list) and p[k] and
                    all(isinstance(item, str) and item.strip() for item in p[k])
                    for k in ('shared_relations', 'state_owners')) for p in pairs):
        raise ValueError('UI change ledger lacks paired surfaces, shared relations or independent state')

    affected = ledger.get('affected_surfaces')
    if not isinstance(affected, list) or not affected or not all(
            isinstance(s, dict) and isinstance(s.get('id'), str) and s['id'].strip() for s in affected):
        raise ValueError('UI change ledger needs affected surface IDs')
    covered = {p[side] for p in pairs for side in ('left', 'right') if isinstance(p[side], str)}
    missing = {s['id'] for s in affected} - covered
    if missing:
        raise ValueError('No counterpart for affected UI: ' + ', '.join(sorted(missing)))


def require_review_scope(ledger, review_entry_ids, receipt=None):
    """Bind discovered review routes to their static scope and optional receipt.

    A source change can run the static half before it has opened a native review
    window.  Supplying a receipt adds the observed-window half.  Ordinary theme
    or shell changes have no discovered review route and return without gaining
    a synthetic review obligation.
    """
    expected = set(review_entry_ids)
    scope = ledger.get("review_scope")
    if not expected and not scope and receipt is None:
        return
    entries = scope.get("entrypoints") if isinstance(scope, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError("Discovered review routes require review_scope entrypoints")
    declared = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Review scope entry must be an object")
        entry_id = entry.get("entry_id")
        check = entry.get("acceptance_check")
        surfaces = entry.get("surface_ids")
        if (not isinstance(entry_id, str) or not entry_id or not isinstance(check, str) or not check
                or not isinstance(surfaces, list) or not surfaces
                or any(not isinstance(item, str) or not item for item in surfaces)):
            raise ValueError("Review scope entry lacks route, receipt check, or affected surfaces")
        if entry_id in declared:
            raise ValueError("Review scope repeats route " + entry_id)
        declared[entry_id] = entry
    missing = expected - set(declared)
    stale = set(declared) - expected
    if missing or stale:
        detail = []
        if missing:
            detail.append("unmapped routes " + ", ".join(sorted(missing)))
        if stale:
            detail.append("stale routes " + ", ".join(sorted(stale)))
        raise ValueError("Review scope does not match discovered routes: " + "; ".join(detail))
    checks_by_route = [entry["acceptance_check"] for entry in declared.values()]
    repeated_checks = sorted({check for check in checks_by_route if checks_by_route.count(check) > 1})
    if repeated_checks:
        raise ValueError("Review routes share receipt checks: " + ", ".join(repeated_checks))
    affected = {item.get("id") for item in ledger.get("affected_surfaces", []) if isinstance(item, dict)}
    pairs = ledger.get("paired_surfaces", [])
    paired = {pair.get(side) for pair in pairs if isinstance(pair, dict) for side in ("left", "right")}
    for entry in declared.values():
        for surface in entry["surface_ids"]:
            if surface not in affected:
                raise ValueError("Review route maps to an undeclared affected surface: " + surface)
            if surface not in paired:
                raise ValueError("Review route maps to an unpaired surface: " + surface)
    if receipt is None:
        return
    if not isinstance(receipt, dict) or receipt.get("status") != "PASS":
        raise ValueError("Native review receipt is not a PASS result")
    checks = receipt.get("checks")
    if not isinstance(checks, dict):
        raise ValueError("Native review receipt lacks checks")
    for entry in declared.values():
        check = entry["acceptance_check"]
        result = checks.get(check)
        if not isinstance(result, dict) or not result or "failure" in result:
            raise ValueError("Review route lacks a passing receipt check: " + check)


def compare(frames):
    """Each frame contains all controls observed, not a list of controls to pass."""
    errors, groups = [], {}
    captions = defaultdict(list)
    for tag, controls in frames.items():
        if tag in ("chat-expanded", "video-expanded", "image-expanded"):
            # Both actions fit side by side in this 1210 x 780 reference window.
            # The accessibility tree includes buttons clipped below a one-row host.
            by_id = {c["id"]: c for c in controls}
            close = by_id.get("ExpandedEditorCloseButton")
            action = by_id.get("ExpandedEditorActionButton")
            if not close or not action or abs(close["y"] - action["y"]) > 1 or action["h"] < 39:
                errors.append(f"{tag}: expanded primary action left its visible command row")
        # A dock can be vertical or horizontal.  The former uses a shared
        # leading column; the latter uses a contiguous centered navigation run.
        # Do not identify either by a fixed list of mode IDs.
        rail = [c for c in controls if c['region'] == 'rail']
        if not rail:
            errors.append(f'{tag}: no rail evidence')
            continue
        horizontal = _horizontal_navigation_group(rail)
        if horizontal:
            rows = horizontal
            compact = False
            orientation = 'horizontal'
        else:
            width = max(c['w'] for c in rail)
            compact = width < 70
            rows = [c for c in rail if c['w'] >= width * .75 and (compact or not c['centered'])]
            orientation = 'vertical'
        groups[tag + '/rail'] = [c['id'] for c in rows]
        # Centered commands and small utility buttons are not leading columns.
        # Keep them visible for review rather than silently dropping them.
        groups[tag + '/independent'] = [c['id'] for c in rail if c not in rows]
        if len(rows) < 3:
            errors.append(f'{tag}: missing rail peers')
            continue
        if orientation == 'horizontal':
            for attr in ('y', 'h'):
                values = [r[attr] for r in rows]
                expected = median(values)
                for row in rows:
                    if abs(row[attr] - expected) > .75:
                        errors.append(f"{tag}: {row['id']} {attr}={row[attr]} vs {expected}")
            for row in rows:
                if not row['centered']:
                    errors.append(f"{tag}: {row['id']} horizontal navigation is not centered")
                if row['iconX'] is None or not (row['x'] <= row['iconX'] <= row['x'] + row['w']):
                    errors.append(f"{tag}: {row['id']} icon and text leave the horizontal navigation item")
                elif row['label'] and (row['textX'] is None or not row['iconX'] < row['textX'] <= row['x'] + row['w']):
                    errors.append(f"{tag}: {row['id']} icon and text leave the horizontal navigation item")
        else:
            for attr in ('x', 'w', 'iconX') if compact else ('x', 'w', 'iconX', 'textX'):
                # Compare leading edges in the same coordinate system. The
                # selected mode group has its own symmetric internal padding.
                def aligned(r):
                    inset = r.get("groupInset", 0)
                    return r[attr] + (2 * inset if attr == "w" else -inset)
                values = [aligned(r) for r in rows if r[attr] is not None]
                expected = median(values) if values else None
                for row in rows:
                    if row[attr] is None or abs(aligned(row) - expected) > .75:
                        errors.append(f"{tag}: {row['id']} {attr}={row[attr]} vs {expected}")
        for c in controls:
            region = c['region']
            if compact and region != 'footer':
                continue
            if not c['label'] or region not in ('composer', 'expanded', 'footer'):
                continue
            if ('expanded' in tag) != (region == 'expanded'):
                continue
            # Editing surfaces share commands. The footer is a separate context.
            scope = 'footer' if region == 'footer' else 'editor'
            captions[scope, c['label']].append((tag, c))

    for (scope, label), peers in captions.items():
        if len({tag for tag, _ in peers}) < 2:
            continue
        key = scope + '/' + label
        groups[key] = [tag + '/' + c['id'] for tag, c in peers]
        signatures = {(tuple(c['icons']), tuple(sorted(c['layers']))) for _, c in peers}
        if len(signatures) > 1:
            errors.append(f'{key}: icon or feedback mismatch {groups[key]}')
    return groups, errors


def _horizontal_navigation_group(rail, tolerance=.75, gap_tolerance=2):
    """Find the contiguous labelled run used by top and bottom navigation."""
    candidates = [item for item in rail if item.get('centered') and (item.get('label') or item.get('iconX') is not None)]
    candidates.sort(key=lambda item: item['x'])
    runs, current = [], []
    for item in candidates:
        if (current and (abs(item['y'] - current[-1]['y']) > tolerance
                         or item['x'] - (current[-1]['x'] + current[-1]['w']) > gap_tolerance)):
            runs.append(current)
            current = []
        current.append(item)
    if current:
        runs.append(current)
    valid = [run for run in runs if len(run) >= 3]
    return max(valid, key=len) if valid else []


def _starter_pair(parent, option):
    """Recognize the paired shortcut/options naming contract, not arbitrary overlap."""
    prefix = 'StarterModule_'
    option_prefix = 'StarterOptions_'
    return (parent['id'].startswith(prefix) and option['id'].startswith(option_prefix)
            and parent['id'][len(prefix):] == option['id'][len(option_prefix):])


def landing_overlap_errors(items):
    """Allow only a paired options button nested inside its shortcut's reserve."""
    errors = []
    for index, item in enumerate(items):
        for other in items[:index]:
            if not geometry.intersects(item, other):
                continue
            parent, option = (other, item) if _starter_pair(other, item) else (item, other)
            if not _starter_pair(parent, option):
                errors.append(f"overlapping landing controls at {item['id']}")
                continue
            if not geometry.contains(parent, option, tolerance=1):
                errors.append(f"paired options control leaves its shortcut at {option['id']}")
            # The option occupies the parent command's intentional right-side reserve.
            if option['x'] < parent['x'] + parent['w'] * .55:
                errors.append(f"paired options control is not in the shortcut reserve at {option['id']}")
    return errors


_TINT_BUTTONS = ("ResumeRecentChat", "SecondRecentChat", "SearchDockButton")
_TINT_STATES = ("rest", "PointerOver", "Normal", "Pressed", "Normal", "PointerOver", "Disabled", "Normal")


def hover_errors(samples):
    """Judge the whole sequence: entering hover alone cannot prove release."""
    errors = []
    for key in _TINT_BUTTONS:
        seq = samples.get(key, [])
        if [s.get("state") for s in seq] != list(_TINT_STATES):
            errors.append(f"{key}: missing hover / release evidence")
            continue
        tint = [s["parts"].get("InteractionTint") for s in seq]
        if (None in tint or not 0 < tint[1] < tint[3] or tint[5] != tint[1]
                or any(tint[i] != 0 for i in (0, 2, 4, 6, 7))):
            errors.append(f"{key}: tint did not respond and reset: {tint}")
        faces = [s["parts"].get("ContentPresenter") for s in seq]
        if (None in faces or not 0 < faces[6] < 1
                or any(value != 1 for i, value in enumerate(faces) if i != 6)):
            errors.append(f"{key}: content opacity did not recover: {faces}")
    focus = samples.get("keyboard", {})
    if (focus.get("focus") != "Keyboard" or not focus.get("systemFocus")
            or focus.get("parts", {}).get("InteractionTint") != 0):
        errors.append("recent chats: keyboard focus missing or mistaken for hover")
    return errors


def observe_hover(app, out):
    """Drive actual WinUI template states, without injecting desktop input."""
    app.resize(1500, 920, allow_offscreen=True)
    app.click("ChatModeItem")
    app.click("NewSessionButton")
    samples = {}
    for key in _TINT_BUTTONS:
        seq = samples[key] = []
        for i, state in enumerate(_TINT_STATES):
            if state != "rest":
                app.req("interaction-state", key, state)
                time.sleep(.16)  # sample beyond the 90 ms transition
            seq.append(dict(state=state, **app.req("interaction-state", key)))
            if key == "ResumeRecentChat" and i in (0, 1, 2, 4):
                app.shot(out / f"recent-{i}-{state}.png")
    app.focus("ResumeRecentChat")
    samples["keyboard"] = app.req("interaction-state", "ResumeRecentChat")
    app.shot(out / "recent-keyboard.png")
    return samples


def evidence_errors(data):
    """Rebuild group membership from evidence instead of trusting the saved verdict."""
    if not isinstance(data, dict) or not data.get('frames'):
        return ['missing related control evidence']
    from overlay_theme import errors as overlay_errors
    frames = data['frames']
    groups, errors = compare(frames)
    errors.extend(overlay_errors(data.get('overlays', {})))
    errors.extend(hover_errors(data.get('hover', {})))
    errors.extend(restored_chat_errors(data.get('restoredChat')))
    pages = data.get('workspace', {})
    if set(pages) != {'chat','video','hanhua'} or any(
            not page.get('workspace') or not page.get('action') or not page.get('composer')
            or not page.get('art') or not page.get('title') for page in pages.values()):
        errors.append('missing shared workspace evidence')
    if any(page.get('status') for page in pages.values()):
        errors.append('unexpected task status on a fresh workspace')
    errors.extend(geometry.shared_geometry_errors(pages))
    if not groups or groups != data.get('groups'):
        errors.append('discovered controls missing from comparison')
    for mode in ('chat', 'video', 'image'):
        expanded = mode + '-expanded'
        # An unrelated matching command such as Insert template must never
        # stand in for the primary command, even when its caption changes.
        def primary(tag, region):
            return [tag + '/' + c['id'] for c in frames.get(tag, [])
                    if c['region'] == region and 'Sheen' in c['layers']
                    # In the idle fixture the same two IDs must not be serving
                    # the separate return-to-progress command.
                    and (mode != 'image' or (c['label'] not in ('返回生成', 'View progress')
                        and c['id'] == ('ImageSubmit' if region == 'composer' else 'ExpandedEditorActionButton')))]
        normal, large = primary(mode, 'composer'), primary(expanded, 'expanded')
        if len(normal) != 1 or len(large) != 1 or not any(
                set(normal + large).issubset(members) for key, members in groups.items()
                if key.startswith('editor/')):
            errors.append(f'{mode}: no matching primary command in expanded editor')
        if groups.get(mode + '/rail') != groups.get(expanded + '/rail'):
            errors.append(f'{mode}: rail peers changed when expanding the editor')
    if not any(k.startswith('footer/') for k in groups):
        errors.append('no shared footer commands')
    for key in ('chat', 'video', 'hanhua', 'compact'):
        if not frames.get(key):
            errors.append(f'missing observation {key}')
    for key in ('chat','chat-expanded','video','video-expanded','image','image-expanded'):
        states = data.get('feedback', {}).get(key, {})
        if [(states.get(s, {}).get('Sheen'), states.get(s, {}).get('Inset'))
            for s in ('rest','pressed','released')] != [(1,0),(0,1),(1,0)]:
            errors.append(f'{key}: incomplete or inconsistent button feedback')
    for lang in ('zh-CN','en-US','intermediate'):
        layout = data.get('layout', {}).get(lang, {})
        pages = layout.get('pages', {})
        if set(pages) != {'chat','video','hanhua'}:
            errors.append(f'{lang}: incomplete workspace sample')
            continue
        errors.extend(lang + ': ' + e for e in geometry.composer_errors(pages))
        # Inspect the surrounding actions too. Correct card coordinates alone
        # cannot rule out a shortcut hidden behind the footer.
        items = layout.get('landing', [])
        if not items or (lang == 'en-US' and not any(e['id'] == 'ResumeRecentChat' for e in items)):
            errors.append(f'{lang}: missing landing actions')
        if not any(e['id'] != 'ResumeRecentChat' for e in items):
            errors.append(f'{lang}: missing shortcuts')
        errors.extend(f"{lang}: {error}" for error in landing_overlap_errors(items))
        for item in items:
            card = pages['chat']['composer']
            if (item['y'] < geometry.bottom(card) - 1 or geometry.bottom(item) > layout['footerY'] + 1
                    or item['x'] < card['x'] - 1 or item['x'] + item['w'] > card['x'] + card['w'] + 1):
                errors.append(f"{lang}: {item['id']} outside available space")
        movement = layout.get('roundtrip', [])
        if len(movement) != 3 or max(movement) - min(movement) > geometry.COMPOSER_INSET_TOLERANCE_DIP:
            errors.append(f'{lang}: empty, typing, cleared card tops {movement}')
    selection = data.get('selection', {})
    checks = {key for entry in selection.get('checks', []) for key in entry}
    if selection.get('status') != 'PASS' or not {'initial','secondArtwork','secondIcon',
            'workspaceOverrideKeepsGlobal','followThemeIcon','restart'}.issubset(checks):
        errors.append('selection round trip failed: ' + data.get('selectionError', 'missing evidence'))
    return errors


def restored_chat_errors(item):
    if (not item or item.get('id') != 'chat-draft'
            or not item.get('details') or not item.get('original')
            or item.get('displayed') != item['original']
            or item.get('retained') != item['original']
            or not item.get('newId') or item['newId'] == item['id']
            or item.get('input') != ''):
        return ['restored conversation draft or newly opened empty conversation is missing']
    return []


def _observe(run, app, out, data):
    from operations import wait_for_workspace
    from footer_actions import enter_studio, prepare_fixture
    # A stale job id alone only restores a draft, without result commands.
    # Keep the input size different from the UI size. A generic TextBox style
    # can replace the editor binding even when the XAML still declares it.
    input_size = 17
    app.ratios = {"UiFontSize": 14, "InputFontSize": input_size}
    app.start(configure=prepare_fixture)
    wait_for_workspace(app)
    app.resize(960,740,allow_offscreen=True)
    import design_parity
    # This fixture restores a nonempty conversation. Verify it first, then
    # explicitly open a blank workspace for the existing home comparison.
    path = app.dir / 'local-chat/data/sessions.json'
    def original():
        return next(s['draftInput'] for s in run.get(path)['sessions'] if s['id'] == 'chat-draft')
    restored = data['restoredChat'] = dict(
        id=app.req('selected','SessionPicker')['id'], original=original(),
        details=app.req('rects')['bounds'].get('ChatDraftDetails'),
        displayed=app.req('value','ChatDraftBodyText')['value'])
    app.shot(out / 'restored-chat.png')
    app.click('NewSessionButton')
    run.wait_value(app, 'MessageInput', '')
    restored.update(newId=app.req('selected','SessionPicker')['id'], retained=original(),
                    input=app.req('value','MessageInput')['value'])
    if faults := restored_chat_errors(restored):
        raise AssertionError(faults)
    data['workspace'] = {}
    homes = {}
    for mode, (tab, status, _, _, footer, _) in run.MODES.items():
        app.click(tab)
        homes[mode] = app.req('rects')
        b = homes[mode]['bounds']
        card, action = design_parity.CARDS[mode], design_parity.ACTIONS[mode]
        faults = design_parity.home_errors(homes[mode], mode)
        if faults:
            raise AssertionError(faults)
        data['workspace'][mode] = dict(workspace=b['WorkspaceLayoutHost'],toolbar=b.get('WorkspaceModeToolbar'), composer=b[card],
            footer=b.get(footer), action=b[action], status=b.get(status), title=b.get('ChapterTitle',b.get('StudioCanvasLabel')),
            label=b.get('SectionLabel'), art=b.get('ChapterArtwork',b.get('StudioArtwork')))
    faults = design_parity.compare_homes(homes)
    if faults:
        raise AssertionError(faults)
    app.resize(1210,780,allow_offscreen=True)
    def capture(key, action=None):
        peers = app.req('visual-peers')
        data['frames'][key] = [c for c in peers if c['region']]
        app.shot(out / (key + '.png'))
        if key in ('chat-expanded', 'video-expanded', 'image-expanded'):
            bounds = app.req('rects')['bounds']
            panel, button = bounds['ExpandedEditorContent'], bounds['ExpandedEditorActionButton']
            data.setdefault('expandedBounds', {})[key] = dict(panel=panel, button=button)
            if (button['x'] < panel['x'] or button['y'] < panel['y']
                    or button['x'] + button['w'] > panel['x'] + panel['w'] + 1
                    or button['y'] + button['h'] > panel['y'] + panel['h'] + 1):
                raise AssertionError(f'{key}: expanded action clipped by dialog: {button}, {panel}')
        if action:
            def layers(frame):
                return next(e['layers'] for e in frame if e['id'] == action)
            states = data['feedback'][key] = {'rest':layers(peers)}
            for state, name in [('Pressed','pressed'), ('Normal','released')]:
                app.req('visual-peers', action, state)
                time.sleep(.24)
                states[name] = layers(app.req('visual-peers'))
                if state == 'Pressed':
                    app.shot(out / (key + '-pressed.png'))
    for mode, (tab,*_,action) in run.MODES.items():
        app.click(tab)
        enter_studio(run, app, mode)
        if mode == 'hanhua':
            capture(mode)
            continue
        field = run.COMPOSER_INNER[mode][0]
        draft = '湖边的芦苇随风轻摆。'
        app.set_value(field,draft)
        run.wait_value(app,field,draft)
        capture(mode,action)
        inline_font = app.req('text-layout', field)['font']
        app.click('Expand' + mode.title() + 'InputButton')
        capture(mode + '-expanded','ExpandedEditorActionButton')
        expanded_font = app.req('text-layout', 'ExpandedEditorText')['font']
        data.setdefault('inputFonts', {})[mode] = dict(inline=inline_font, expanded=expanded_font)
        if any(abs(size - input_size) > .1 for size in (inline_font, expanded_font)):
            raise AssertionError(f'{mode}: input size {input_size}, inline {inline_font}, expanded {expanded_font}')
        app.click('ExpandedEditorCloseButton')
        run.wait_value(app,field,draft)
    # Image has its own navigation and editor controls; sample its idle draft
    # rather than pairing a running task's return/cancel action with submit.
    app.click('ImageDockButton')
    draft = '湖边的芦苇随风轻摆。'
    app.set_value('ImagePrompt', draft)
    image_draft = data['imageDraft'] = dict(inline=run.wait_value(app, 'ImagePrompt', draft))
    capture('image', 'ImageSubmit')
    inline_font = app.req('text-layout', 'ImagePrompt')['font']
    app.click('ExpandImagePrompt')
    image_draft['expanded'] = run.wait_value(app, 'ExpandedEditorText', draft)
    capture('image-expanded', 'ExpandedEditorActionButton')
    expanded_font = app.req('text-layout', 'ExpandedEditorText')['font']
    data.setdefault('inputFonts', {})['image'] = dict(inline=inline_font, expanded=expanded_font)
    if any(abs(size - input_size) > .1 for size in (inline_font, expanded_font)):
        raise AssertionError(f'image: input size {input_size}, inline {inline_font}, expanded {expanded_font}')
    app.click('ExpandedEditorCloseButton')
    image_draft['restored'] = run.wait_value(app, 'ImagePrompt', draft)
    app.click(run.MODES['hanhua'][0])
    enter_studio(run, app, 'hanhua')
    app.resize(600,700,allow_offscreen=True)
    capture('compact')
    for key in ('video','hanhua'):
        app.click(run.MODES[key][0])
        enter_studio(run, app, key)
        capture(key+'-stacked')
    # Empty settings panels intentionally have no task command strip.
    # Compare the same history item's real commands before and after resize.
    app.select("HanhuaSessionPicker", "hanhua-history")
    capture("history-stacked")
    app.resize(1210,780,allow_offscreen=True)
    capture("history-wide")
    # An interrupted task has one recovery instruction. It is not a log event.
    status = app.req("value", "HanhuaJobStatus")["value"]
    assert "上次汉化未完成" in status, status
    if "JobLogText" in app.req("rects")["bounds"]:
        assert status not in app.req("value", "JobLogText")["value"], "recovery instruction repeated in log"
    data["recoveryNoticeOnlyInStatus"] = True
    data['hover'] = observe_hover(app, out)


def _narrow(run, app, out, language):
    from footer_actions import enter_studio
    from operations import wait_for_workspace
    from settings_layout import wait_for_settled_bounds
    def configure(root):
        data = root / 'local-chat/data'
        run.put(data/'reading-layout.json', dict(UiFontSize=15 if language == 'intermediate' else 22))
        (data/'ui-language.txt').write_text('en-US' if language == 'en-US' else 'zh-CN','utf8')
    app.start(configure=configure)
    wait_for_workspace(app)
    app.resize(460,675,allow_offscreen=True)
    pages, tops = {}, []
    for mode, (tab,_,_,card,footer,action) in run.MODES.items():
        app.click(tab)
        if language == 'en-US':
            app.click('NewSessionButton')
        enter_studio(run, app, mode)
        if mode == 'chat':
            # A new session can still be sliding into place before the first keystroke.
            # Keep the typing and clearing samples at their original times.
            wait_for_settled_bounds(app, card)
        b = app.req('rects')['bounds']
        content = run.COMPOSER_INNER[mode][0]
        pages[mode] = dict(composer=b[card],inner=dict(content=b[content],action=b[action],
            **run.composer_tools(mode, b),outerScroller='HanhuaComposerScrollViewer' in b))
        app.shot(out / f'{language}-{mode}.png')
        if mode == 'chat':
            landing = [e for e in app.req('visual-peers') if e['region'] == 'landing']
            footer_y = b[footer]['y'] if footer in b else geometry.bottom(b['WorkspaceLayoutHost'])
            tops.append(b[card]['y'])
            for value in ('好',''):
                app.set_value(content,value)
                run.wait_value(app,content,value)
                time.sleep(.25)
                tops.append(app.req('rects')['bounds'][card]['y'])
                app.shot(out / f"{language}-{'typed' if value else 'cleared'}.png")
    return dict(pages=pages,roundtrip=tops,landing=landing,footerY=footer_y)


def check(run, exe, out, desktop):
    import appearance_selection
    out.mkdir(exist_ok=True,parents=True)
    import overlay_theme
    data = dict(frames={}, feedback={}, layout={})
    data['overlays'] = overlay_theme.check(exe, out/'overlays', desktop)
    with tempfile.TemporaryDirectory(prefix='localai-related-',ignore_cleanup_errors=True) as temp:
        for variant in ('ordinary','zh-CN','en-US','intermediate'):
            app = run.Client(exe,Path(temp)/variant,False,history=variant in ('ordinary','en-US'),desktop=desktop)
            try:
                if variant == 'ordinary':
                    _observe(run,app,out,data)
                    data['groups'], _ = compare(data['frames'])
                else:
                    data['layout'][variant] = _narrow(run,app,out,variant)
            finally:
                app.stop()
                run.put(out/'observations.json',data)
    try:
        data['selection'] = appearance_selection.check(run,exe,out,desktop)
    except AssertionError as exc:
        data['selectionError'] = str(exc)
    run.put(out/'observations.json',data)
    return data
