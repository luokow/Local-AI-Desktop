"""Pure geometry checks shared by live capture and recorded regressions."""
from pathlib import Path
import json

TOLERANCE_DIP = 3
CLEARANCE_DIP = 3.5
HTCLIENT = 1
COMPOSER_INSET_TOLERANCE_DIP = 2
WIDE_SPLIT_MINIMUM = 860


def right(rect): return rect['x'] + rect['w']
def bottom(rect): return rect['y'] + rect['h']


def contains(outer, inner, tolerance=2):
    return (inner['x'] >= outer['x'] - tolerance and inner['y'] >= outer['y'] - tolerance
            and right(inner) <= right(outer) + tolerance and bottom(inner) <= bottom(outer) + tolerance)


def settings_errors(settings, width=float('inf')):
    """Return title-bar/close-button errors for one settings snapshot."""
    errors = []
    close = settings.get('close')
    if close is None:
        return ['settings close is missing']
    if settings.get('clearanceDip', -float('inf')) < CLEARANCE_DIP:
        errors.append('settings close overlaps title bar or lacks clearance')
    if settings.get('hitTest') != [HTCLIENT, HTCLIENT]:
        errors.append('settings close intersects native non-client area')
    if close['x'] + close['w'] > width + 1:
        errors.append('settings close beyond window')
    return errors


def shared_geometry_errors(pages):
    # Public workspace bounds and the common toolbar remain aligned. The three
    # workspaces intentionally no longer share one composer column: chat keeps
    # its centred input while video and translation use a right settings card.
    errors = []
    contracts = (
        ('workspace', 'xywh'), ('toolbar', 'xywh'), ('footer', 'yh'),
        ('action', 'h'), ('status', 'xywh'),
    )
    for key, axes in contracts:
        values = [page[key] for page in pages.values() if page.get(key)]
        for axis in axes:
            spread = max((item[axis] for item in values), default=0) - min((item[axis] for item in values), default=0)
            if len(values) > 1 and spread > TOLERANCE_DIP:
                errors.append(f'{key}.{axis} inconsistent: {[round(item[axis], 2) for item in values]}')

    return errors


def state_errors(state):
    """Return the geometry failures for one captured window state."""
    errors = []
    pages = state.get('pages', {})
    for name, panel in pages.items():
        # An idle landing may deliberately collapse its task-status surface.
        # Status remains captured and compared when a task or error exposes it.
        required = ['workspace','composer','action']
        if name != 'chat' or not panel.get('welcome',False):
            required.append('toolbar')
            if not panel.get('split') and not panel.get('stacked'):required.append('footer')
        if any(panel.get(key) is None for key in required):
            errors.append(f'{name} missing shared workspace geometry')
            continue
        workspace, composer, footer, action = (panel[key] for key in ('workspace', 'composer', 'footer', 'action'))
        if not contains(workspace, action): errors.append(f'{name} primary action clipped')
        for key in ('toolbar', 'composer', 'footer'):
            if panel.get(key) and not contains(workspace, panel[key]): errors.append(f'{name} {key} clipped by workspace')
        if footer and bottom(composer) > footer['y'] + 1: errors.append(f'{name} composer overlaps footer')
        if panel.get('toolbar') and bottom(panel['toolbar']) > composer['y'] + 1: errors.append(f'{name} composer overlaps toolbar')
        if panel.get('title') and not contains(workspace, panel['title']):
            errors.append(f'{name} title clipped by workspace')

    errors.extend(shared_geometry_errors(pages))

    settings = state.get('settings')
    if settings:
        errors.extend(settings_errors(settings, state.get('width', float('inf'))))
    return errors


def intersects(first, second):
    return (max(first['x'], second['x']) < min(right(first), right(second))
            and max(first['y'], second['y']) < min(bottom(first), bottom(second)))


def composer_errors(pages, common_vertical=True):
    """Check each real card without imposing chat's column on workbenches."""
    errors, content_lefts, content_tops = [], [], []
    action_rights, action_bottoms, action_tops, action_heights = [], [], [], []
    composer_bottoms, composer_heights = [], []
    for name, panel in pages.items():
        composer, inner = panel.get('composer'), panel.get('inner')
        if not composer or not inner:
            errors.append(f'{name} missing composer inner geometry')
            continue
        for key in ('content', 'action'):
            child = inner.get(key)
            if child is None:
                errors.append(f'{name} missing composer {key}')
            elif not contains(composer, child):
                errors.append(f'{name} composer {key} is clipped')
        tools = inner.get('tools')
        tool_items = inner.get('toolItems')
        if tools is None:
            # Translation settings are deliberately housed in the main right
            # card, not a separate toolbar row.
            if name != 'hanhua':
                errors.append(f'{name} missing composer tools')
        elif not contains(composer, tools):
            errors.append(f'{name} composer tools are clipped')
        if inner.get('outerScroller'):
            errors.append(f'{name} retains an outer composer scrollbar')
        if inner.get('content') and inner.get('action'):
            content_lefts.append(inner['content']['x'] - composer['x'])
            content_tops.append(inner['content']['y'] - composer['y'])
            action_rights.append(right(composer) - right(inner['action']))
            action_bottoms.append(bottom(composer) - bottom(inner['action']))
            action_tops.append(inner['action']['y'])
            action_heights.append(inner['action']['h'])
            if intersects(inner['content'], inner['action']):
                errors.append(f'{name} composer content overlaps primary action')
            if tool_items is not None:
                # Translation's submit-actions grid deliberately contains the
                # primary action. Test its visible helper controls instead of
                # comparing that parent grid with its own child button.
                for item in tool_items:
                    if not contains(composer, item):
                        errors.append(f'{name} composer tool is clipped')
                    elif intersects(item, inner['action']):
                        errors.append(f'{name} composer tools overlap primary action')
            elif inner.get('tools') and intersects(inner['tools'], inner['action']):
                errors.append(f'{name} composer tools overlap primary action')
            if inner['action']['w'] < 72 or inner['action']['h'] < 40:
                errors.append(f'{name} primary action is below the minimum target size')
        composer_bottoms.append(bottom(composer))
        composer_heights.append(composer['h'])
    contracts=[]
    # Keep the flag for existing callers, but only require control sizing.
    # Card tops, bottoms and primary-action Y are workspace-specific now.
    if common_vertical:
        contracts.append(('composer primary action height', action_heights))
    for label, values in contracts:
        if len(values) > 1 and max(values) - min(values) > COMPOSER_INSET_TOLERANCE_DIP:
            errors.append(f'{label} inconsistent: {[round(value, 2) for value in values]}')
    return errors


def directory_action_errors(directory):
    """Check that a directory choice reads as an action and preserves its result."""
    errors = []
    source = directory.get('source')
    picker = directory.get('picker')
    start = directory.get('start')
    native = directory.get('nativePicker')
    # An empty TextBlock has no UIA rectangle, so the ordinary empty state
    # legitimately reports null.  It must never be exposed as a TextBox.
    if source is not None and source.get('control') != 'TextBlock':
        errors.append('directory source looks editable')
    if picker is None or picker.get('control') != 'Button' or not picker.get('enabled'):
        errors.append('directory picker is not an enabled button')
    if 'homeBefore' in directory:
        before = directory['homeBefore']
        after = directory.get('homeAfterCancel')
        for state in (before, after):
            entry = (state or {}).get('entry') or {}
            if (entry.get('control') != 'Button' or entry.get('enabled') is not True
                    or state.get('hasStart') is not False or state.get('hasSource') is not False
                    or not state.get('hint') or not state.get('session')):
                errors.append('directory home must expose only a working picker before selection')
        if before != after:
            errors.append('directory home changed after initial cancel')
        if not source or start is not None:
            errors.append('directory home needs a selected source and no initial start button')
    elif start is None or start.get('enabled') is not False:
        errors.append('directory start action is enabled before selection')
    if not native:
        return errors + ['directory picker interaction is missing']
    if native.get('initialCancel') != 'cancelled':
        errors.append('directory picker did not cancel natively before selection')
    if native.get('before') != native.get('afterInitialCancel'):
        errors.append('directory changed after initial cancel')
    if native.get('select') != 'selected' or native.get('cancelAfterSelect') != 'cancelled':
        errors.append('directory picker did not complete select then cancel')
    selected = native.get('selectedPath')
    if not selected or native.get('afterCancel') != selected:
        errors.append('directory selection was lost after cancel')
    if native.get('restoredAfterWorkspaceSwitch') != selected:
        errors.append('directory selection was lost after workspace switch')
    if native.get('startAfterSelect', {}).get('enabled') is not True:
        errors.append('directory start action stayed disabled after selection')
    return errors


HEIGHT_WORKSPACES = ('chat', 'video', 'hanhua', 'image')
SHARED_HEIGHT_PHASES = (
    'initial', 'chat-grown', 'chat-grown-160', 'chat-manual',
    'video-manual', 'hanhua-manual', 'image-manual', 'restart-manual',
    'restored-automatic', 'restart-automatic',
)


def shared_height_errors(phases, tolerance=2, required_phases=SHARED_HEIGHT_PHASES, workspaces=HEIGHT_WORKSPACES):
    """Check one shared preference through drag, page switches, and restart."""
    errors = []
    for phase, snapshot in phases.items():
        heights = snapshot.get('heights')
        geometry = snapshot.get('geometry')
        if not heights or set(heights) != set(workspaces):
            errors.append(f'{phase} missing required composer heights')
            continue
        if any(not isinstance(value, (int, float)) or value <= 0 for value in heights.values()):
            errors.append(f'{phase} has an invalid composer height')
        if not geometry or set(geometry) != set(workspaces):
            errors.append(f'{phase} missing required composer geometries')
            continue
        for name, item in geometry.items():
            card, action = item.get('card'), item.get('action')
            if not card or not action or not contains(card, action):
                errors.append(f'{phase} {name} primary action leaves its card')
        layout = snapshot.get('savedLayout')
        if layout is not None:
            legacy = ('VideoInputRatio', 'HanhuaInputRatio')
            if any(key in layout and layout[key] is not None for key in legacy):
                errors.append(f'{phase} wrote legacy page height')
    for phase in required_phases:
        if phase not in phases:
            errors.append(f'missing persistence phase {phase}')
    for phase in [*(name + '-manual' for name in workspaces), 'restart-manual']:
        if phase in phases and phases[phase].get('savedLayout', {}).get('ManualInputRatio') is None:
            errors.append(f'{phase} lost shared manual height')
    for phase in ('restored-automatic', 'restart-automatic'):
        if phases.get(phase, {}).get('savedLayout', {}).get('ManualInputRatio') is not None:
            errors.append(f'{phase} retained manual height after restore')
    # Different workspace structures can have different card heights. Compare
    # every workspace with itself across persistence and automatic restore.
    def compare_phase_heights(before, after, label):
        initial, restored = (phases.get(before, {}).get('heights', {}),
                             phases.get(after, {}).get('heights', {}))
        for name in workspaces:
            if name in initial and name in restored and abs(initial[name] - restored[name]) > tolerance:
                errors.append(f'{label} changed {name} composer height')
    compare_phase_heights(workspaces[-1] + '-manual', 'restart-manual', 'restart-manual')
    compare_phase_heights('initial', 'restored-automatic', 'restored-automatic')
    compare_phase_heights('initial', 'restart-automatic', 'restart-automatic')
    return errors


def self_test():
    fixtures = Path(__file__).parent / 'fixtures' / 'geometry'
    old = json.loads((fixtures / 'old-layout.json').read_text(encoding='utf-8'))
    # Page-specific columns are valid: a review/settings workbench must not be
    # rejected merely because its text is not centred like the chat landing.
    left = json.loads((fixtures / 'passing-layout.json').read_text(encoding='utf-8'))
    left_errors = state_errors(left)
    if left_errors:
        raise AssertionError(f'Valid page-specific columns were rejected: {left_errors}')
    current = json.loads((fixtures / 'centered-layout.json').read_text(encoding='utf-8'))
    old_errors = state_errors(old)
    if not any('footer.y inconsistent' in error for error in old_errors):
        raise AssertionError(f'Old footer drift was accepted: {old_errors}')
    if not any('settings close overlaps title bar' in error for error in old_errors):
        raise AssertionError(f'Old title-bar overlap was accepted: {old_errors}')
    current_errors = state_errors(current)
    if current_errors:
        raise AssertionError(f'Known passing capture was rejected: {current_errors}')
    old_inner = {
        'chat': {'composer': {'x': 10, 'y': 10, 'w': 300, 'h': 120},
                 'inner': {'content': {'x': 26, 'y': 60, 'w': 220, 'h': 44},
                           'tools': {'x': 26, 'y': 20, 'w': 110, 'h': 28},
                           'action': {'x': 250, 'y': 74, 'w': 42, 'h': 28}}},
        'hanhua': {'composer': {'x': 10, 'y': 10, 'w': 300, 'h': 120},
                   'inner': {'content': {'x': 34, 'y': 60, 'w': 212, 'h': 44},
                             'tools': {'x': 34, 'y': 60, 'w': 212, 'h': 44},
                             'action': {'x': 238, 'y': 74, 'w': 42, 'h': 28},
                             'outerScroller': True}},
    }
    inner_errors = composer_errors(old_inner)
    if not any('outer composer scrollbar' in error for error in inner_errors):
        raise AssertionError(f'Old outer scrollbar was accepted: {inner_errors}')
    parent_grid = {'hanhua': {'composer': {'x': 10, 'y': 10, 'w': 300, 'h': 120},
                              'inner': {'content': {'x': 34, 'y': 30, 'w': 212, 'h': 24},
                                        'tools': {'x': 34, 'y': 70, 'w': 212, 'h': 40},
                                        'toolItems': [],
                                        'action': {'x': 34, 'y': 70, 'w': 212, 'h': 40}}}}
    if composer_errors(parent_grid):
        raise AssertionError('A submit-actions parent was misread as a sibling toolbar')
    overlapping_tool = json.loads(json.dumps(parent_grid))
    overlapping_tool['hanhua']['inner']['toolItems'] = [{'x': 34, 'y': 70, 'w': 32, 'h': 32}]
    if not any('composer tools overlap primary action' in error for error in composer_errors(overlapping_tool)):
        raise AssertionError('An overlapping visible translation helper was accepted')
    old_transition = json.loads((fixtures / 'old-transition.json').read_text(encoding='utf-8'))
    legacy_pages = ('chat', 'video', 'hanhua')  # Frozen captures from before the image workspace.
    transition_required = ('chat-manual', 'restart-manual', 'restored-automatic', 'restart-automatic')
    old_transition_errors = (
        directory_action_errors(old_transition['directory'])
        + shared_height_errors(old_transition['height'], required_phases=transition_required, workspaces=legacy_pages))
    for expected in ('directory source looks editable', 'directory selection was lost after workspace switch',
                     'restart-automatic retained manual height after restore',
                     'restored-automatic changed hanhua composer height'):
        if not any(expected in error for error in old_transition_errors):
            raise AssertionError(f'Old transition defect was accepted: {old_transition_errors}')
    passing_transition = json.loads((fixtures / 'passing-transition.json').read_text(encoding='utf-8'))
    passing_transition_errors = (
        directory_action_errors(passing_transition['directory'])
        + shared_height_errors(passing_transition['height'], required_phases=transition_required, workspaces=legacy_pages))
    if passing_transition_errors:
        raise AssertionError(f'Known passing transitions were rejected: {passing_transition_errors}')
    home = dict(entry=dict(control='Button',enabled=True), hint='选择目录', session='A',
                hasSource=False, hasStart=False)
    current_picker = dict(passing_transition['directory'], start=None, source=dict(control='TextBlock'),
                          homeBefore=home, homeAfterCancel=home)
    if directory_action_errors(current_picker):
        raise AssertionError('Returning to the same picker home was rejected')
    for bad in (dict(hasStart=True), dict(hasSource=True), dict(session='B'), dict(entry={})):
        if not directory_action_errors(dict(current_picker,homeAfterCancel=dict(home,**bad))):
            raise AssertionError(f'Broken picker cancellation accepted: {bad}')
    # A shared but wrong card height must not pass merely because the three
    # current pages agree.  This is the regression that phase-to-phase checks
    # are intended to reject.
    restart_drift = json.loads(json.dumps(passing_transition['height']))
    restart_drift['hanhua-manual'] = json.loads(json.dumps(restart_drift['chat-manual']))
    restart_drift['restart-manual'] = json.loads(json.dumps(restart_drift['chat-manual']))
    restart_drift['restart-manual']['heights'] = {'chat': 187, 'video': 187, 'hanhua': 187}
    restart_drift['restart-manual']['geometry'] = {
        name: {'card': {'x': 0, 'y': 311, 'w': 400, 'h': 187},
               'action': {'x': 300, 'y': 445, 'w': 96, 'h': 40}}
        for name in ('chat', 'video', 'hanhua')}
    drift_errors = shared_height_errors(restart_drift, required_phases=transition_required, workspaces=legacy_pages)
    if 'restart-manual changed chat composer height' not in drift_errors:
        raise AssertionError(f'Equal but wrong persisted height was accepted: {drift_errors}')
    return {'oldFailures': old_errors + left_errors + inner_errors, 'passingState': current['label']}


if __name__ == '__main__':
    print(json.dumps(self_test(), ensure_ascii=False, indent=2))
