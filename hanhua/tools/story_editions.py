"""Compare confirmed story edits, without creating or recovering the previous work."""
from collections import defaultdict
import json
from pathlib import Path
import os
import re

import renpy_text as rp
import story_changes as changes
import story_external as external
import story_formats as fmt
import story_review as sr
import translation_memory as tm

require=fmt.require


def _previous(current,selected):
    source=Path(selected).absolute()
    require(not str(source).startswith(("\\\\","//")),"请选本机的旧版目录。")
    source=fmt.secure(source,folder=True)
    dest=external.candidate(current.engine,source)
    if current.engine=="renpy" and (source/fmt.MANIFEST).is_file():
        dest=fmt.secure(source,folder=True)
        info=json.loads(fmt.secure(dest/fmt.MANIFEST).read_text("utf-8-sig")).get("story") or {}
        source=Path(info.get("source",""))
        require(source.is_absolute() and not str(source).startswith(("\\\\","//")),
                "无法核实简中副本来源，请选旧版原作。")
    work=external.record_path(current.work.parent,current.engine,source,dest)
    require(work.is_dir(),"未找到对应的旧版剧情改译记录，请核对目录和工作区。")
    fmt.secure(work,folder=True)
    for old in (source,dest):
        fmt.secure(old,folder=True)
        for new in (current.source,current.dest,current.work):
            require(not old.is_relative_to(new) and not new.is_relative_to(old),
                    "请选另一版游戏，两个版本的目录不能重叠。")
    files=fmt.inventory(current.engine,source,dest)
    old=external.ScriptState(current.engine,source,dest,work,*files)
    require(not os.path.lexists(sr._owned(old,changes.JOURNAL)),
            "旧版有未完成的写回。请先打开旧版剧情审校核对，再比较。")
    old.load(readonly=True)
    return old


def _identity(state):
    if state.engine=="renpy":
        fields=defaultdict(list)
        for name,path in state.inputs.items():
            if name==fmt.MANIFEST:
                continue
            for m in re.finditer(r"^define[ \t]+config\.(name|save_directory)[ \t]*=[ \t]*(.+)$",
                                 rp._read_rpy(path)[0],re.M):
                field,value=m[1],_statement(m[2])
                if field=="name" and value.startswith("_(") and value.endswith(")"):
                    value=value[2:-1]
                fields[field].append(rp._literal(value))
        require(all(len(fields[k])==1 and (fields[k][0] or "").strip() for k in ("name","save_directory")),
                "未找到唯一的 Ren’Py 作品名和存档标识，不能确认是同一作品。")
        return fields["save_directory"][0],fields["name"][0]
    folders=[p for p in state.source.glob("*_Data") if p.is_dir()]
    require(len(folders)==1,"无法唯一确定 Unity 数据目录。")
    info=fmt.secure(folders[0],folder=True)/"app.info"
    require(info.is_file() and info.stat().st_size<=4096,"缺少可核实的 Unity 作者和作品名。")
    pair=fmt.secure(info).read_text("utf-8-sig").splitlines()
    require(len(pair)==2 and all(v.strip() for v in pair),"缺少可核实的 Unity 作者和作品名。")
    return tuple(v.strip() for v in pair)


def _statement(line):
    """Strip a trailing script comment but retain # inside quoted conditions."""
    quote=""
    escaped=False
    for i,c in enumerate(line):
        if escaped:
            escaped=False
        elif c=="\\":
            escaped=True
        elif quote:
            if c==quote:
                quote=""
        elif c in "\"'":
            quote=c
        elif c=="#":
            return line[:i].strip()
    return line.strip()


def _context_keys(state,rows,wanted):
    """Use source statements only. Ignore comments and line numbers, not changed branches."""
    keys={}
    by_file=defaultdict(dict)
    for row in rows:
        if row["format"]=="rpy" and row["source"] in wanted:
            by_file[row["file"]][row["location"]["index"]]=row
    if not by_file:
        return keys
    declarations=defaultdict(list)
    for name,path in state.inputs.items():
        if name==fmt.MANIFEST:
            continue
        raw=rp._read_rpy(path)[0]
        for speaker,expr in re.findall(r"^define[ \t]+([A-Za-z_]\w*)[ \t]*=[ \t]*(.+)$",raw,re.M):
            declarations[speaker].append(expr.strip())
    for name,positions in by_file.items():
        lines=rp._read_rpy(state.inputs[name])[0].splitlines()
        body=[(i,len(s)-len(s.lstrip()),_statement(s)) for i,s in enumerate(lines,1)
              if s.strip() and not s.lstrip().startswith("#")]
        stack=[]
        for j,(n,indent,text) in enumerate(body):
            while stack and stack[-1][0]>=indent:
                stack.pop()
            if n in positions:
                row=positions[n]
                speaker=row["speaker"]
                definition=declarations[speaker]
                ancestors=tuple(block for _,block in stack)
                # An unlabelled block, a dynamic alternative or unresolved speaker
                # cannot be treated as a stable occurrence across script versions.
                if (row["location"]["owner"] and ancestors and ancestors[0].startswith("label ")
                        and not any(re.match(r"(?:elif|else)\b",v) for v in ancestors)
                        and (not speaker or len(definition)==1)):
                    left=body[j-1][1:] if j else ()
                    right=body[j+1][1:] if j+1<len(body) else ()
                    branch=[]
                    if row["kind"]=="choice":
                        for idx in range(j+1,len(body)):
                            if body[idx][1]<=indent:
                                break
                            branch.append(body[idx][1:])
                    bridge=row.get("bridge",{})
                    if row["kind"]!="choice" or branch:
                        keys[row["id"]]=tm.fingerprint([name,row["kind"],speaker,definition,text,
                            ancestors,indent,left,right,branch,bridge.get("source"),bridge.get("speaker")])
            if text.endswith(":"):
                stack.append((indent,text))
    return keys


def _human(old):
    for key,edit in old.state["overrides"].items():
        if (isinstance(edit,dict) and edit.get("locked") is True and edit.get("automatic") is False
                and edit.get("remember") is True and isinstance(edit.get("source"),str)
                and isinstance(edit.get("target"),str) and edit.get("story_batch")):
            yield key,edit


def _proof(state):
    return [state.owner,state._revision,state.source_hashes,state.state["dest_hashes"],
            state.state.get("characters",{})]


def _baseline(old,key,edit):
    # Before the previous translation was also saved on the edit, it only
    # lived in its matching undo record. Never guess it from another sentence.
    for job in reversed(old.state["story_undo"]):
        if job.get("stamp")==edit["story_batch"]:
            record=job.get("items",{}).get(key,{})
            return (record.get("digest")==tm.fingerprint(edit) and
                    edit.get("previous",record.get("previous"))==record.get("previous")),record.get("previous")
    # Only the most recent twenty writes are undoable. Older confirmed edits
    # still have their position, text and, in new records, a copy of the baseline.
    return True,edit.get("previous")


def _classify(item,live,edit,baseline):
    item.update(current=live["translation"],place=live["place"],key=live["id"])
    if live["protected"]:
        return "protected",live["protection"]
    if live["translation"]==edit["target"]:
        return "same","新版已是这条译文，不重复写入。"
    if live["global_text"] and baseline!=live["translation"]:
        return "review","新版共享译文与旧版改前不同，或缺少旧版改前记录，保留现译。"
    try:
        sr.checked_text(live,edit["target"])
    except ValueError as exc:
        return "review",str(exc)
    if live["global_text"]:
        return "ready","共用译文，采用后影响所有相同原文的位置。"
    return "ready","同一场景，人物、相邻原文和分支均吻合，只改这一处。"


def _character_rows(old,state,old_rows,new_rows,*,enough_context):
    """Offer explicit character cards only after a same-work edition match.

    Old voice and mention anchors are fingerprints of exact old locations.  A
    new edition may move or split those locations, so importing them would turn
    a card into false evidence.  The card itself is portable once its source
    name is still independently present in the new edition.
    """
    from character_memory import _contains, profile
    from collections import Counter

    old_text=[r["source"] for r in old_rows]
    new_text=[r["source"] for r in new_rows]
    current=state.state.get("characters",{})
    result=[]
    cards=old.state.get("characters",{})
    identities=Counter(p["source"].strip() for p in cards.values()
                       if isinstance(p,dict) and isinstance(p.get("source"),str))
    for pid,raw in cards.items():
        item=dict(id="character:"+str(pid),kind="character",source="",target="",current="",previous="",
                  place="",shared=False)
        try:
            card=profile(**raw)
            require(bool(pid) and card["id"]==pid,"档案编号与记录不一致。")
        except (TypeError,ValueError):
            item.update(status="review",reason="旧版角色档案格式不完整，保留旧版。")
            result.append(item)
            continue
        item.update(source=card["source"],target=card["target"],previous=card["label"] or "角色档案")
        same_name=[p for p in current.values() if p.get("source")==card["source"]]
        fields=("source","target","previous","label","style","forms","auto")
        item["details"]={k:card[k] for k in fields}
        if same_name:
            item.update(current=" / ".join(p["target"] for p in same_name),place="本版角色档案")
        if identities[card["source"]]!=1 or len(same_name)>1:
            item.update(status="review",reason="存在同名角色，需先核对身份。")
        elif (same_name and current.get(pid,same_name[0])==same_name[0]
              and all(same_name[0].get(k)==card[k] for k in fields)):
            item.update(status="same",reason="本版已有相同角色档案。")
        elif (pid in current or same_name or not enough_context or
              not any(_contains(text,card["source"],name=True) for text in old_text) or
              not any(_contains(text,card["source"],name=True) for text in new_text)):
            item.update(status="review",reason="角色身份或新版原名依据不足，保留旧版待核。")
        else:
            item["card"]=card
            item.update(status="ready",reason="沿用确认过的译名、称呼、身份和语气；旧版标记位置不迁入新版。")
        result.append(item)
    return result


def compare(state,selected):
    return _plan(state,selected)[0]


def _plan(state,selected):
    require(state.engine in ("unity","renpy"),"此格式暂不支持旧版核对。")
    state.check_review_inputs()
    old=_previous(state,selected)
    identity=_identity(state)
    require(identity==_identity(old),"两版的作品标识不同，不能沿用。")
    original=fmt.collect(old)
    earlier={r["id"]:r for r in original}
    require(len(earlier)==len(original),"旧版记录存在重复位置，不能沿用。")
    report=sr.analyze(state,check=False)
    rows=report["rows"]
    current=defaultdict(list)
    manual=list(_human(old))
    wanted={edit["source"] for _,edit in manual}
    old_context=_context_keys(old,original,wanted)
    new_context=_context_keys(state,rows,wanted)
    old_counts=defaultdict(int)
    for r in original:
        if r["id"] in old_context:
            old_counts[r["source"],old_context[r["id"]]]+=1
    for row in rows:
        current[row["format"],row["source"]].append(row)
    common={r["source"] for r in original if len(r["source"].strip())>=6
            and (r["format"],r["source"]) in current}
    # A template can retain the same publisher, title and stock prompts.
    # Require enough common dialogue from the smaller edition, excluding
    # the line under consideration. Additions to the new release cost nothing.
    smaller=min(len({r["source"] for r in group if len(r["source"].strip())>=6})
                for group in (original,rows))
    result=[]
    for key,edit in manual:
        prev=earlier.get(key)
        item=dict(id=key,source=edit["source"],target=edit["target"],current="",place="",
                  previous=prev["place"] if prev else "",shared=prev["global_text"] if prev else False)
        result.append(item)
        valid,baseline=_baseline(old,key,edit)
        if (not valid or not prev or prev["source"]!=edit["source"] or prev["translation"]!=edit["target"]
                or prev["location"]!=edit.get("location")):
            item.update(status="review",reason="旧版已改动，现有文件与确认记录不符。")
            continue
        matches=current[prev["format"],prev["source"]]
        excluded=int(prev["source"] in common)
        enough_context=len(common)-excluded>=max(2,(smaller-excluded+9)//10)
        if matches and not prev["global_text"]:
            context=old_context.get(key)
            candidates=matches
            matches=[r for r in matches if context and new_context.get(r["id"])==context]
            if len(matches)!=1 or old_counts[prev["source"],context]!=1:
                item["candidates"]=[(r["place"],r["speaker"],r["translation"]) for r in candidates[:3]]
                item.update(status="review",reason="说话人、相邻对白或分支已变化，或同句无法唯一定位。")
                continue
        if not matches:
            item.update(status="missing",reason="新版没有找到相同原文，可能已改写或删除。")
        elif not enough_context:
            item.update(status="review",reason="除这句外，缺少足够的共同原文来确认版本。")
        elif len(matches)!=1:
            item.update(status="review",reason="同句有多个位置，不能唯一确定。")
        else:
            item["status"],item["reason"]=_classify(item,matches[0],edit,baseline)
    # Character cards have no one-to-one dialogue candidate.  They require
    # the same independent common-dialogue proof as a carried edit, including
    # two six-character lines and ten percent of the smaller edition.
    character_context=len(common)>=max(2,(smaller+9)//10)
    result.extend(_character_rows(old,state,original,rows,enough_context=character_context))
    old.check_review_inputs()
    state.check_review_inputs()
    stamp=tm.fingerprint([identity,_proof(old),_proof(state),result,report["identity"]])
    def recheck():
        old.check_review_inputs()
        require(not os.path.lexists(sr._owned(old,changes.JOURNAL)) and
                _identity(state)==identity==_identity(old),"旧版或作品标识有变化，请重新对比。")
    return dict(rows=result,stamp=stamp,previous=str(old.source),title=identity[-1]),report,recheck


def accept(state,selected,ids,*,expected):
    plan,report,recheck=_plan(state,selected)
    require(expected==plan["stamp"],"版本、译文或人工记录有变化，请重新对比。")
    available={r["id"]:r for r in plan["rows"] if r["status"]=="ready"}
    require(ids and len(set(ids))==len(ids) and set(ids)<=available.keys(),
            "只可写回所选的可沿用条目。")
    chosen=[available[key] for key in ids]
    characters=[r for r in chosen if r.get("kind")=="character"]
    require(not characters or len(characters)==len(chosen),
            "角色档案与对白改译请分两批沿用，便于单独撤回。")
    if characters:
        return changes.write_profiles(state,[r["card"] for r in characters],recheck=recheck)
    index={row["id"]:row for row in report["rows"]}
    answers=[]
    for key in ids:
        r=available[key]
        answers.append(sr._answer(index[r["key"]],"change","沿用旧版人工改译 · "+r["previous"],r["target"]))
    return changes.write(state,answers,recheck=recheck)
