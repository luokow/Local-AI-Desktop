"""Transactional, occurrence-scoped story patches for an already translated copy."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from game_texture_files import texture_access, linked
import review_quality as qc
import rm_embed
import story_review as sr
import translation_memory as tm

JOURNAL = "剧情修复写入中.json"
_BACKUPS = "剧情修复备份"


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _ensure(ok, problem="剧情位置已有变化，请重新分析后再写回。"):
    if not ok:
        raise ValueError(problem)


def _put(path, data, expected):
    """Do not replace an unexpected revision, even during recovery."""
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
            temp=Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        _ensure(not linked(path) and path.resolve()==path and path.is_file() and path.stat().st_nlink==1
                and tm.file_revision(path)==expected, "文件在写回前被其他程序修改，请先核对。")
        os.replace(temp,path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _target(state,name):
    if hasattr(state,"story_target"):
        return state.story_target(name)
    _ensure(isinstance(name,str) and re.fullmatch(r"(?:Map\d+|CommonEvents|Actors|Troops)\.json",name),
            "不支持向此游戏文件写入剧情修复。")
    return state._safe_destination_file(name)


def _folder(state,stamp):
    _ensure(isinstance(stamp,str) and re.fullmatch("[0-9a-f]{32}",stamp))
    root=state.work/_BACKUPS
    folder=root/stamp
    _ensure(not linked(root) and not linked(folder) and folder.resolve()==folder,"修复备份路径异常。")
    return folder


def _backup(state,stamp,name,digest):
    _target(state,name)
    path=_folder(state,stamp)/name
    _ensure(path.is_file() and not linked(path) and path.stat().st_nlink==1
            and path.resolve()==path,"备份位置异常。")
    data=path.read_bytes()
    _ensure(_hash(data)==digest,"修复备份已经改变，请保留当前副本。")
    return data


def _restore(state, journal):
    """Roll back only this transaction's partial writes. Never overwrite a third version."""
    _ensure(journal["owner"]==[str(state.source),str(state.dest),str(state.work)],"修复记录属于另一份游戏。")
    before,after=journal["before"],journal["after"]
    _ensure(isinstance(before,dict) and before and before.keys()==after.keys())
    review=tm.file_revision(state.review_path)
    _ensure(review in (journal["review_before"],journal["review_after"]),"修复时复核记录已被外部更改。")
    rollback=[]
    for name,digest in before.items():
        path=_target(state,name)
        revision=tm.file_revision(path)
        _ensure(revision in (digest,after[name]),"上次修复中断后副本又发生了变化，已停止恢复。")
        if review==journal["review_after"]:
            _ensure(revision==after[name],"复核记录已提交，但成品已发生变化。")
        elif revision!=digest:
            rollback.append((path,_backup(state,journal["stamp"],name,digest),revision))
    for path,data,revision in rollback:
        _put(path,data,revision)
        _ensure(tm.file_revision(path)==_hash(data),"恢复未完成，请保留备份。")
    sr._owned(state,JOURNAL).unlink()


def recover(state):
    """Called only if a previous process left a journal after verifying task ownership."""
    with texture_access(state.dest,inspect_only=True):
        path=sr._owned(state,JOURNAL)
        if path.exists():
            try:
                _restore(state,json.loads(path.read_text("utf-8-sig")))
            except (KeyError,TypeError,AttributeError) as exc:
                raise ValueError("修复记录不完整，请保留备份并核对副本。") from exc


def _by_file(rows):
    groups=defaultdict(list)
    for r in rows:
        groups[(r["file"],r["location"].get("owner"))].append(r)
    return groups


def _align(rows, original, output, owner):
    a,b=qc._commands(original,owner),qc._commands(output,owner)
    expected={r["location"]["index"]:r["translation"] for r in rows if r["kind"]=="message"}
    positions=qc._align(a,b,expected)
    return b,positions


def _read(row,positions):
    try:
        source,text=qc._command_text(row,positions)
    except qc._BAD as exc:
        raise ValueError("不能唯一定位当前对白或选项，保留现状。") from exc
    _ensure(source==row["source"] and text.replace("\r","")==row["translation"].replace("\r",""),
            "此位置尚有未写入的改译或事件已更新，请先核对。")
    return positions[row["location"]["index"]]


def _span(commands,index,current):
    header=commands[index]
    end,lines=qc._block(commands,index)
    while len(lines)<len(current) and end<len(commands) and commands[end]==header:
        end,more=qc._block(commands,end)
        if not more:
            break
        lines.extend(more)
    _ensure(lines==current and lines)
    return end


def _profile(row, original, output):
    """Only an identified actor's profile, never the adjacent name or nickname."""
    loc=row["location"]
    _ensure(row["file"]=="Actors.json" and row["kind"]=="db" and loc["field"]=="profile"
            and qc._field(original,loc)==row["source"] and qc._field(output,loc)==row["translation"])
    return qc._by_id(output,loc["id"])


def _plan(state,rows,values):
    """Patch just the observed output blocks. Never flush unrelated, pending review edits."""
    changed={r["file"] for r in rows if r["id"] in values}
    before={f:_target(state,f).read_bytes() for f in changed}
    original={f:rm_embed.load_json(state.source_data/f) for f in changed}
    output={f:json.loads(raw.decode("utf-8-sig")) for f,raw in before.items()}
    for (file,owner),group in _by_file(rows).items():
        targets=[r for r in group if r["id"] in values]
        if not targets:
            continue
        if not owner:
            for row in targets:
                _profile(row,original[file],output[file])["profile"]=values[row["id"]]
            continue
        commands,positions=_align(group,original[file],output[file],owner)
        offsets={id(cmd):i for i,cmd in enumerate(commands)}
        for row in sorted(targets,key=lambda r:-r["location"]["index"]):
            _,header,_,lines=_read(row,positions)
            value=values[row["id"]]
            if row["kind"]=="choice":
                header["parameters"][0][row["location"]["choice"]]=value
                continue
            if row["kind"]=="plugin_text":
                header["parameters"][3]["text"]=value
                continue
            start=offsets[id(header)]
            end=_span(commands,start,lines)
            replacements=value.split("\n")
            if len(replacements)==len(lines):
                actual=[c for c in commands[start:end] if c.get("code") in (401,405)]
                _ensure(len(actual)==len(replacements))
                for item,text in zip(actual,replacements):
                    item["parameters"][0]=text
            else:
                _ensure(all(not set(c).difference({"code","parameters","indent"}) and len(c["parameters"])==1
                            for c in commands[start:end] if c.get("code") in (401,405)),
                        "这一段包含扩展数据，仅可保留原有行数。")
                build=rm_embed.rebuild_message if row["kind"]=="message" else rm_embed.rebuild_scroll
                commands[start:end]=build(header,value)
    return before,{f:json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode("utf8") for f,obj in output.items()}


def _verify(state,rows,values):
    """Read from disk, independently realign and compare every requested location."""
    if hasattr(state,"verify_story"):
        return state.verify_story(rows,values)
    checked=set()
    effective=[dict(r,translation=values.get(r["id"],r["translation"])) for r in rows]
    for (name,owner),group in _by_file(effective).items():
        targets=[r for r in group if r["id"] in values]
        if not targets:
            continue
        original=rm_embed.load_json(state.source_data/name)
        output=rm_embed.load_json(_target(state,name))
        if not owner:
            for row in targets:
                _profile(row,original,output)
                checked.add(row["id"])
            continue
        _,positions=_align(group,original,output,owner)
        for row in targets:
            _read(row,positions)
            checked.add(row["id"])
    _ensure(checked==set(values),"写回后没有找到全部位置，正在恢复。")
    return len(checked)


def _commit(state,report,before,after,updated,values,stamp,*,recheck=None):
    from rm_text_review import _atomic_json
    path=sr._owned(state,JOURNAL)
    _ensure(not path.exists(),"有尚未结束的修复，请重新打开复核。")
    folder=_folder(state,stamp)
    folder.mkdir(parents=True,exist_ok=False)
    old_hash={name:_hash(data) for name,data in before.items()}
    new_hash={name:_hash(data) for name,data in after.items()}
    for name,data in before.items():
        with (folder/name).open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _ensure(old_hash[name]==state.state["dest_hashes"].get(name)
                and tm.file_revision(folder/name)==old_hash[name],"备份与副本不一致，已停止写回。")
    updated["dest_hashes"].update(new_hash)
    state.check_review_inputs()
    if recheck:
        recheck()
    data=json.dumps(updated,ensure_ascii=False,indent=2).encode("utf8")
    journal=dict(stamp=stamp,owner=[str(state.source),str(state.dest),str(state.work)],before=old_hash,after=new_hash,
                 review_before=state._revision,review_after=_hash(data))
    _atomic_json(path,journal)
    try:
        for name,value in after.items():
            _put(_target(state,name),value,old_hash[name])
        verified=_verify(state,report["rows"],values)
        _ensure(state._destination_hashes()==updated["dest_hashes"],"成品校验失败，未提交复核决定。")
        if hasattr(state,"check_story_source"):
            state.check_story_source()
        else:
            _ensure(state._source_revision=={p.name:tm.file_revision(p) for p in state.source_data.glob("*.json")}
                and tm.file_revision(state.locations_path)==state._locations_revision
                and json.loads(state.translation_path.read_text("utf-8-sig"))==state.translations,
                "核对期间原文或译表有变化，未提交修复。")
        if recheck:
            recheck()
        _put(state.review_path,data,state._revision)
    except Exception:
        _restore(state,journal)
        raise
    state.state=updated
    state._revision=journal["review_after"]
    path.unlink()
    return dict(verified=verified,files=sorted(before),backup=str(folder))


def write(state,answers,*,automatic=False,recheck=None):
    """Write only the selected, unchanged occurrences or the doubly verified subset."""
    with texture_access(state.dest,inspect_only=True):
        report=sr.analyze(state)
        index={r["id"]:r for r in report["rows"]}
        updated=deepcopy(state.state)
        values={}
        decisions={}
        stamp=uuid4().hex
        for answer in answers:
            key=answer["id"]
            row=index.get(key)
            _ensure(row and not row["protected"] and key not in values and answer.get("verdict")=="change"
                    and answer.get("signature")==row["signature"],"现译、位置、保护状态或上下文已变化，未覆盖。")
            text=sr.checked_text(row,answer.get("proposal"))
            if automatic:
                proof=sr.auto_evidence(row,text,witness=answer.get("witness"))
                _ensure(answer.get("auto") is True and proof and answer.get("proof")==proof,
                        "证据不足，仅可人工核对后采用。")
            edit=state.make_edit(row,text,lock=True,note=("自动修复" if automatic else "剧情核译")+" · "+answer["reason"][:160])
            edit.update(story_batch=stamp,remember=not automatic,automatic=bool(automatic))
            updated["overrides"][key]=edit
            decisions[key]=dict(previous=row["translation"],digest=tm.fingerprint(edit))
            values[key]=text
        _ensure(values,"没有符合条件的改译。")
        if hasattr(state,"plan_story"):
            before,after=state.plan_story(report["rows"],values)
        else:
            before,after=_plan(state,report["rows"],values)
        job=dict(stamp=stamp,items=decisions,before={f:_hash(b) for f,b in before.items()},
                 after={f:_hash(b) for f,b in after.items()})
        updated["story_undo"]=(list(updated.get("story_undo",[]))+[job])[-20:]
        return _commit(state,report,before,after,updated,values,stamp,recheck=recheck)


def can_undo(state):
    return bool(state.state.get("story_undo"))


def write_profiles(state, profiles, *, recheck=None, replace=False):
    with texture_access(state.dest,inspect_only=True):
        return _write_profiles(state,profiles,recheck=recheck,replace=replace)


def _save_cards(state,updated):
    data=json.dumps(updated,ensure_ascii=False,indent=2).encode("utf8")
    _put(state.review_path,data,state._revision)
    _ensure(state.review_path.read_bytes()==data,"档案写入后又有变化，请重新打开核对。")
    state.state=updated
    state._revision=_hash(data)


def _write_profiles(state, profiles, *, recheck=None, replace=False):
    """Carry confirmed character cards without carrying old scene anchors.

    Character anchors identify a particular occurrence in one edition.  They
    cannot safely identify a moved or rewritten occurrence in the next one, so
    this transaction imports only the explicit card and starts its anchors
    empty.  It shares the normal undo stack so the existing "undo last batch"
    control also reverses this import.
    """
    from character_memory import profile

    state.check_review_inputs()
    if recheck:
        recheck()
    updated=deepcopy(state.state)
    before={}
    after={}
    people=updated.setdefault("characters", {})
    for item in profiles:
        checked=profile(**item)
        key=checked["id"]
        _ensure(key not in after,"同批角色档案的编号不能重复。")
        current=people.get(key)
        _ensure(current is None or replace, "本版已有同编号角色档案，请重新对比。")
        _ensure(current is None or current.get("source")==checked["source"],
                "请为不同原名另建角色档案，避免转移旧标记。")
        if any(other!=key and p.get("source")==checked["source"] and
               (not checked["label"] or not p.get("label") or p["label"]==checked["label"])
               for other,p in people.items()):
            raise ValueError("本版已有同名角色档案，请重新对比。")
        before[key]=deepcopy(current)
        # Voice and mention anchors contain old-edition location evidence.
        # Keep the explicit card but require the user to bind new locations.
        checked["voices"]=[]
        checked["mentions"]=[]
        people[key]=checked
        after[key]=deepcopy(checked)
    _ensure(after,"没有可沿用的角色档案。")
    stamp=uuid4().hex
    updated["story_undo"]=(list(updated.get("story_undo",[]))+[
        dict(stamp=stamp,kind="characters",before_profiles=before,after_profiles=after)
    ])[-20:]
    state.check_review_inputs()
    if recheck:
        recheck()
    _save_cards(state,updated)
    return dict(verified=len(after),files=[],backup="",profiles=sorted(after))


def undo(state):
    with texture_access(state.dest,inspect_only=True):
        report=sr.analyze(state)
        _ensure(can_undo(state),"没有可撤回的剧情修复。")
        updated=deepcopy(state.state)
        job=updated["story_undo"].pop()
        if job.get("kind")=="characters":
            before,after=job.get("before_profiles"),job.get("after_profiles")
            _ensure(isinstance(before,dict) and isinstance(after,dict) and before.keys()==after.keys() and after,
                    "角色档案撤回记录不完整，请保留当前结果。")
            people=updated.setdefault("characters",{})
            _ensure(all(people.get(key)==value for key,value in after.items()),
                    "角色档案已经另作修改，请保留新决定。")
            for key,value in before.items():
                if value is None:
                    people.pop(key,None)
                else:
                    people[key]=value
            state.check_review_inputs()
            _save_cards(state,updated)
            return dict(verified=len(after),files=[],backup="",profiles=sorted(after))
        values={}
        for key,rec in job["items"].items():
            current=updated["overrides"].get(key)
            _ensure(current and current.get("story_batch")==job["stamp"] and tm.fingerprint(current)==rec["digest"],
                    "其中一处已经另行修改，请在正文中逐处核对。")
            del updated["overrides"][key]
            values[key]=rec["previous"]
        before={name:_target(state,name).read_bytes() for name in job["after"]}
        _ensure(before and {name:_hash(data) for name,data in before.items()}==job["after"],
                "这批修复之后已有写回，请保留后续修改。")
        _ensure(job["before"].keys()==before.keys())
        after={name:_backup(state,job["stamp"],name,h) for name,h in job["before"].items()}
        return _commit(state,report,before,after,updated,values,uuid4().hex)

