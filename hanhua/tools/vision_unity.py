"""Read-only Unity screenshot review. A dictionary hit never establishes a visible texture."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
import re

import vision_review as vr
import vision_sprites as sprites
from vision_sprites import plain_path


@dataclass(frozen=True)
class Trace:
    source: str
    translation: str
    locations: tuple[str, ...]
    status: str
    button: sprites.Button | None = None
    tinted: bool = False
    local: str = ""
    score: float = 0.
    # Keep the visible reading as source for screenshot comparison. This
    # separate value is only for navigating to a matching dictionary entry.
    story_key: str | None = None


def game_data(root):
    if not root.is_absolute() or not plain_path(root,root) or not root.is_dir():
        raise ValueError("请选择本机 Unity 游戏目录，文件夹不能是链接。")
    choices = [p for p in root.glob("*_Data") if plain_path(root,p) and p.is_dir()]
    if len(choices)!=1:
        raise ValueError("请选择只含一个 *_Data 文件夹的 Unity 游戏目录。")
    return choices[0]


def _lookup(session, root, wanted, notices, *, reverse=None, locked=None):
    """Keep all exact matches. Ignore transformations, regex and unsupported scopes."""
    import unity_xuat as xu
    records,targets = defaultdict(list),set()
    if not wanted:
        return records,targets
    first = {s[0] for s in wanted} | {"\\"}
    last = {s[-1] for s in wanted} | {"n","t","r"}
    separator = re.compile(r"(?<!\\)=")
    folder = xu.text_dir(root)
    if not plain_path(root,folder) or not folder.is_dir():
        notices.append("未找到可读的简体中文词典，只核对画面。")
        return records,targets
    ignored = {"_preprocessors.txt", "_postprocessors.txt", "_substitutions.txt"}
    budget = 96*1024**2
    skipped = 0
    for path in xu.dictionary_paths(folder):
        session.wait()
        if path.name.lower() in ignored:
            continue
        terms = locked is not None and path.name.lower()==xu.TERMS_NAME
        try:
            if not plain_path(root,path) or not path.is_file() or path.stat().st_size>min(budget,48*1024**2):
                skipped += 1
                continue
            budget -= path.stat().st_size
            with path.open(encoding="utf-8-sig") as stream:
                for number,line in enumerate(stream,1):
                    if not number%2048:
                        session.wait()
                    line = line.strip()
                    if not line or line.startswith(("//","#","r:","sr:")):
                        if re.match(r"#\s*(set|unset|if|enable|disable)\b",line,re.I):
                            skipped += 1
                            break
                        continue
                    # Large generated variant lists contain many escapes. An exact source
                    # must start with a possible initial and a target must end with a final.
                    if not terms and line[0] not in first and line[-1] not in last:
                        continue
                    if "\\" in line:
                        pair = separator.split(line,1)
                        if len(pair)!=2:
                            continue
                        key,value = pair
                        if "\\" in key:
                            key = xu.xuat_unescape(key)
                        if "\\" in value and (key in wanted or line[-1] in last):
                            value = xu.xuat_unescape(value)
                    else:
                        key,sep,value = line.partition("=")
                        if not sep:
                            continue
                    if terms and key:
                        locked.update(src for src in xu.UI_REFERENCES if key in src)
                    if value in wanted and key != value and key:
                        targets.add(value)
                        if reverse is not None:
                            reverse[value].append((key,f"{path.name} 第 {number} 行"))
                    if key in wanted:
                        records[key].append((f"{path.name} 第 {number} 行",value))
        except (OSError, UnicodeError):
            skipped += 1
    if skipped:
        notices.append(f"{skipped} 份词典含条件规则、无法读取或超出限制，结果只供核对。")
    return records,targets


def _reading(hit):
    return (hit.get("raw_text") or hit.get("text") or "").strip()


def _button_row(match, hits, local, records, targets):
    """An inactive text sibling is only a clue. Never substitute unrelated hidden wording."""
    original = " ".join(_reading(h) for h in hits)
    raw = list(dict.fromkeys([*local,original]))
    readings = [s for s in raw if s]
    exact = [s for s in readings if records.get(s) or s in targets]
    button = match.button
    hint = button.inactive
    notes = []
    inferred = False
    if len(exact)==1:
        text = exact[0]
    elif (not exact and records.get(hint) and hint not in targets and 4<=len(hint)<=24
          and any(len(s)==len(hint) and sum(a!=b for a,b in zip(s,hint))==1 for s in local)):
        text = hint
        inferred = True
        notes.append("局部读数差一字，按同按钮停用文字和词典推测，请看原图确认。")
    else:
        text = readings[0] if readings else ""
    if hint and text and hint!=text:
        notes.append(f"停用文字「{hint}」与画面不同，未采用。")
    row = _row({"text":text,"box":list(match.box)},records,targets)
    trace = row.trace
    status = trace.status
    locations = trace.locations
    if len(exact)>1:
        status = "读数有分歧"
        notes.append("不同读数都能在词典中找到，请看原图确认。")
        locations = tuple(f"{s} → {v or '空'}（{p}）" for s in exact for p,v in records.get(s,()))
        row.suspect = True
    elif inferred:
        status = "原字待核"
    elif status=="画面仍是原文":
        status = "贴图仍是原文"
    elif not text:
        status = "原字待核"
        row.suspect = True
    if row.suspect and trace.translation and len(exact)<=1:
        notes.append("画面笔画与按钮贴图相符。先查贴图，重复改词典可能无效。")
    elif status!="画面仍是原文":
        notes.extend(row.notes)
    row.kind = "高亮按钮" if match.tinted else "按钮贴图"
    row.ocr = original
    row.notes = notes
    row.uncertain_reading = (row.uncertain_reading or inferred or len(exact)>1 or
                             bool(hits and not local and any(vr.weak_ocr(h) for h in hits)))
    row.trace = Trace(text,trace.translation if len(exact)<=1 else "",locations,status,
                      button,match.tinted," / ".join(dict.fromkeys(local)),match.score)
    return row


def _contains(box, hit):
    if not hit:
        return False
    a,b,c,d = box
    x,y,r,s = hit
    area = max(0,min(c,r)-max(a,x))*max(0,min(d,s)-max(b,y))
    return area>=.5*max(1,(r-x)*(s-y)) and (s-y)<2*(d-b)


def _button_hit(box, hit, local):
    if _contains(box,hit.get("box")):
        return True
    # At small resolutions OCR padding can exceed the ink itself. Collapse
    # only an enclosing, centred box with two identical local readings.
    if not hit.get("box") or local!=[_reading(hit)]*2 or vr.weak_ocr(hit):
        return False
    a,b,c,d=box
    x,y,r,s=hit["box"]
    return (x<=a<c<=r and y<=b<d<=s and r-x<=1.45*(c-a) and s-y<=2*(d-b)
            and abs(a+c-x-r)<=.45*(d-b) and abs(b+d-y-s)<=.45*(d-b))


def _row(hit, records, targets):
    original = text = _reading(hit)
    entries = records.get(text,())
    choices = {v for _,v in entries}
    translation = next(iter(choices)) if len(choices)==1 else ""
    locations = tuple(place for place,_ in entries)
    notes = []
    suspect = vr.kana(text)
    if len(choices)>1:
        status = "词典有分歧"
        suspect = True
        notes.append("多条记录译法不同，不能判断游戏实际采用哪一条。")
        locations = tuple(f"{place} → {value or '空'}" for place,value in entries)
    elif text in targets and entries:
        status = "原译待核"
        notes.append("这既是词典中的原文，也是其他条目的译文。")
        suspect = False
    elif "�" in text or "□□" in text:
        status = "疑似缺字"
        suspect = True
        notes.append("请在原图确认方框或替换符，也可能是识别错误。")
    elif text in targets:
        status = "译文含假名" if suspect else "与译文相同"
    elif translation and translation!=text and (suspect or re.search(r"[\u3400-\u9fff]",text)):
        status = "画面仍是原文"
        suspect = True
        notes.append("词典已有译文。仅凭同文记录无法确认显示来源。")
    elif suspect:
        status = "日文待核"
    else:
        status = "仅供对照"
    if hit.get("confidence",1)<.8 or hit.get("reasons"):
        notes.append("整图读数不稳，请核对原图。")
    trace = Trace(text,translation,locations,status)
    return vr.Finding("画面",original,"",hit.get("box"),suspect,notes=notes,trace=trace,
                      uncertain_reading=vr.weak_ocr(hit))


def _line_pairs(hits):
    """Only consider consecutive left-aligned lines of similar size, never snippets."""
    result = defaultdict(list)
    ordered = sorted((h for h in hits if h.get("box") and _reading(h)),
                     key=lambda h:(h["box"][1],h["box"][0]))
    for upper,lower in zip(ordered,ordered[1:]):
        left,y,_,bottom = upper["box"]
        x,top,_,end = lower["box"]
        h = min(bottom-y,end-top)
        if (h<=0 or max(bottom-y,end-top)>1.5*h or abs(left-x)>h/2
                or not -h/4<=top-bottom<=h/2 or vr.weak_ocr(upper) or vr.weak_ocr(lower)):
            continue
        a,b = _reading(upper),_reading(lower)
        if min(len(a),len(b))<2:
            continue
        for sep in ("<br>","<br/>","\n"):
            result[a+sep+b].append((upper,lower))
    return result


def _trace_display(row, reverse, definitions, complete, pairs=()):
    """Read-only reverse lookup. A Chinese line may translate multiple originals."""
    import unity_xuat as xu
    readings = [s for s in [row.reference,*pairs] if s in reverse]
    found = [item for s in readings for item in reverse[s]]
    if not found:
        return
    keys = {key for key,_ in found}
    trace = row.trace
    locations = trace.locations + tuple(f"{key}（{place}）" for key,place in found)
    key = next(iter(keys))
    if (len(keys)>1 and complete and not row.uncertain_reading and trace.status=="与译文相同"
            and readings==[row.reference] and all(
                xu.UI_REFERENCES.get(k)==row.reference and
                {v for _,v in definitions.get(k,())}=={row.reference} for k in keys)):
        row.notes.append("多种原文采用相同的界面译法，保留全部来源。")
        row.trace=replace(trace,status="同译多来源",locations=locations,story_key="")
        return
    if (len(keys)!=1 or not complete or trace.locations or row.suspect or row.uncertain_reading
            or len(readings)!=1 or {v for _,v in definitions.get(key,())}!=set(readings)):
        row.notes.append("译文来源或读数不唯一，请对照原图与词典核实。")
        if trace.status=="与译文相同":
            trace=replace(trace,status="读数待核" if row.uncertain_reading else "来源待核")
            if (not row.uncertain_reading and len(keys)==1 and
                    len({v for _,v in definitions.get(key,())})>1):
                trace=replace(trace,status="词典有分歧")
                locations=tuple(f"{key} → {v or '空'}（{p}）" for p,v in definitions[key])
                row.suspect=True
        key = ""
    else:
        if readings[0]!=row.reference:
            row.notes.append("相邻两行合起来与词典换行译文一致。")
            trace = replace(trace,status="两行与译文相同")
        row.notes.append("按画面译文反查。仅定位同文词条，仍需核对实际场景。")
    row.trace = replace(trace,locations=locations,story_key=key)


def _ui_review(row, locked):
    """A reverse hit explains the wording on screen, not whether it is appropriate."""
    import unity_xuat as xu
    key=row.trace.story_key
    if (row.trace.status!="与译文相同" or not key or key in locked
            or row.uncertain_reading or row.suspect):
        return
    if hint:=xu.ui_review_hint(key,row.reference):
        row.candidate=hint
        row.suspect=True
        row.notes.append(xu.ui_review_reason(key))
        row.trace=replace(row.trace,status="界面用词待核")


def _caption_row(label, local, inside, records, targets, reverse, definitions, complete, locked):
    """An active object can be hidden by its presenter. Require matching *pixels* too."""
    import unity_xuat as xu
    if len(local)!=2 or not local[0] or local[0]!=local[1] or len(inside)>1:
        return
    text=local[0]
    src=label.source
    if inside and (_reading(inside[0])!=text or vr.weak_ocr(inside[0])):
        return
    entries=records.get(src,())
    dests={v for _,v in entries}
    if text not in dests and text!=src and not xu.ui_review_hint(src,text):
        return
    hit=inside[0] if inside else {"text":text,"box":list(label.box)}
    row=_row(hit,records,targets)
    row.kind="文字按钮" if label.button else "界面文字"
    if not inside:
        row.ocr=""
        row.notes.append("整图未读到，按控件范围复读。")
    row.notes.append(f"场景对照「{label.scene} / {label.control}」，控件原文「{src}」。请看图确认。")
    row.trace=replace(row.trace,local=text)
    _trace_display(row,reverse,definitions,complete)
    if text!=src and len(dests)>1:
        # Include the values which did NOT match the screenshot, and retain
        # any other possible origins. A layout hint never breaks a tie.
        locations=tuple(f"{src} → {v or '空'}（{p}）" for p,v in entries)
        locations+=tuple(f"{k}（{p}）" for k,p in reverse.get(text,()) if k!=src)
        row.trace=replace(row.trace,status="词典有分歧",story_key="",locations=locations)
        row.notes.append("同一控件原文存在不同译法，请核对游戏加载的是哪一份。")
        row.suspect=True
    elif text!=src and src in locked:
        row.notes.append("已有人工改译或指定用词，保留当前选择。")
        if row.trace.story_key!=src:
            row.trace=replace(row.trace,story_key="")
    elif text!=src and row.trace.story_key and row.trace.story_key!=src:
        # Another dictionary key owns this screen text. Don't link the wrong entry.
        row.trace=replace(row.trace,status="原译待核",story_key="")
        row.suspect=True
        row.notes.append("控件原文与反查词条不同，请核实版本或场景。")
    elif row.trace.status=="来源待核" and xu.ui_review_hint(src,text):
        row.suspect=True
        row.notes.append("控件用途可能影响译法，来源未确定，未选择词条。")
    elif (text!=src and text not in dests and len(dests)==1 and next(iter(dests))
          and complete and not row.trace.locations):
        # An older screenshot may still show the bad label after its dictionary
        # was repaired. This is a comparison only, not a new writable binding.
        row.trace=replace(row.trace,translation=next(iter(dests)),status="画面与词典不符",
                          locations=tuple(f"{src}（{p}）" for p,_ in entries),story_key="")
        row.suspect=True
        row.notes.append("请核对截图版本、游戏实际加载的词典与显示范围。")
    else:
        _ui_review(row,locked)
    return row


def inspect(session, shot, root: Path, read, preview, *, locked=()):
    shot.check_current()
    session.wait()
    data = game_data(root)
    notices = []
    captions=[]
    matches = sprites.locate(session,data,shot.image,notices,captions=captions)
    regions=[m.box for m in matches]+[c.box for c in captions]
    partial = ""
    if regions:
        try:
            hits,local = read(session,shot,regions=regions)
        except ValueError as exc:
            notices.append(str(exc))
            partial = "仅定位贴图"
            hits,local = [],[[] for _ in regions]
    else:
        hits,local = read(session,shot),[]
        notices.append("未定位到可核对的按钮贴图，仍可能有未识别的图中文字。")
    session.wait()
    shot.check_current()
    if preview and hits:
        preview(vr.Report([vr.Finding("初识别",_reading(h),"",h.get("box"),vr.kana(_reading(h)))
                           for h in hits],partial="本机初识别"))
    session.report("正在逐条对照当前游戏的简体中文词典")
    wanted = {_reading(h) for h in hits} | {s for group in local for s in group}
    wanted.update(m.button.inactive for m in matches)
    wanted.update(c.source for c in captions)
    pairs = _line_pairs([h for h in hits if not any(_contains(m.box,h.get("box")) for m in matches)])
    wanted.update(pairs)
    reverse = defaultdict(list)
    warnings = []
    locked=set(locked)
    records,targets = _lookup(session,root,wanted-{""},warnings,reverse=reverse,locked=locked)
    # Recheck all definitions of any candidate, including a conflicting
    # translation that did not match any visible line on the first pass.
    candidates = {k for group in reverse.values() for k,_ in group}
    definitions,_ = _lookup(session,root,candidates,warnings)
    notices.extend(dict.fromkeys(warnings))
    remaining = list(hits)
    rows = []
    for m,boost in zip(matches,local):
        inside = [h for h in remaining if _button_hit(m.box,h,boost)]
        row=_button_row(m,inside,boost,records,targets)
        if (row.trace.status=="与译文相同" and
                (boost==[row.reference]*2 or (not boost and len(inside)==1 and not vr.weak_ocr(inside[0])))):
            _trace_display(row,reverse,definitions,not warnings)
            _ui_review(row,locked)
        rows.append(row)
        remaining = [h for h in remaining if h not in inside]
    for caption,boost in zip(captions,local[len(matches):]):
        inside=[h for h in remaining if _contains(caption.box,h.get("box"))]
        row=_caption_row(caption,boost,inside,records,targets,reverse,definitions,not warnings,locked)
        if row:
            rows.append(row)
            remaining=[h for h in remaining if h not in inside]
    links = defaultdict(list)
    for text,groups in pairs.items():
        if text not in reverse:
            continue
        for group in groups:
            if any(_reading(h) in targets or _reading(h) in records for h in group):
                continue
            for h in group:
                links[id(h)].append(text)
    for hit in remaining:
        if _reading(hit):
            row = _row(hit,records,targets)
            _trace_display(row,reverse,definitions,not warnings,links[id(hit)])
            _ui_review(row,locked)
            rows.append(row)
    session.checkpoint()
    shot.check_current()
    return vr.Report(rows,notices=notices,partial=partial)
