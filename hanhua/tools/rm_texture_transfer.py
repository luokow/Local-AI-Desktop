"""Revalidate an explicit UI decision against both game versions before reusing it."""
from __future__ import annotations

from contextlib import ExitStack,contextmanager
from pathlib import Path
import io
import json
import time
from uuid import uuid4

from game_texture_files import texture_access,linked
from game_texture_local import encode_image,sha256
from rm_ui_session import _Store,_quality,_asset,_HASH,check
from rm_version_textures import _book,_source
from rm_version_bridge import same_project,project_identity
from review_quality import glossary,missing_terms

GROUPS=("reuse","changed","copy_changed","existing","invalid","different_project","conflict","inherited")
_RECOVERABLE=(OSError,ValueError,TypeError,RuntimeError,KeyError,AttributeError,IndexError,OverflowError)


def _token(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf8"))


def _path(path):
    p=Path(path)
    check(p.is_absolute() and not linked(p) and p.is_dir(),"所选目录不是有效的本机工程。")
    return p.resolve(strict=True)


def _clean_records(work):
    state=work/"ui-decisions"
    check(not linked(work.parent) and not linked(state) and not linked(work/"source.txt")
          and (not state.exists() or state.is_dir()),"贴图记录位置异常。")
    for name in ("decisions.json","writing.json"):
        file=state/name
        check(not linked(file) and (not file.exists() or file.is_file() and file.stat().st_nlink==1),"贴图记录不是独立文件。")
    check(not (state/"writing.json").exists(),"有中断的贴图决定，请先重新打开对应版本的贴图复核。")


def _store(work,dest):
    work,dest=_path(work),_path(dest)
    _clean_records(work)
    check(not linked(dest/"来源.txt"),"中文副本的来源不可靠。")
    return _Store(_source(work),dest,work,create=False)


@contextmanager
def _pair(old_work,work,dest):
    current=_store(work,dest)
    old_work=_path(old_work)
    _clean_records(old_work)
    check(old_work!=current.work,"不能从当前版本沿用贴图。")
    old_source=_source(old_work)
    index=_book(old_work,old_source)
    if not index["choices"]:
        yield None,current
        return
    old=_store(old_work,index["dest"])
    check(old.source!=current.source and old.dest!=current.dest,"请选择另一版游戏的工作目录。")
    roots=(old.source,current.source,old.dest,current.dest,old.work,current.work)
    check(not any(a.is_relative_to(b) for i,a in enumerate(roots) for j,b in enumerate(roots) if i!=j),
          "新旧版本的原件、副本与工作目录不能重叠。")
    with ExitStack() as stack:
        for root in sorted((old.dest,current.dest),key=lambda p:str(p).casefold()):
            stack.enter_context(texture_access(root,inspect_only=True))
        _clean_records(old.work)
        _clean_records(current.work)
        yield old,current


def _decisions(store):
    store.validate()
    _clean_records(store.work)
    return _book(store.work,store.source,store.dest)["choices"]


def _verified(old,name,rec):
    """The old copy must still show exactly the accepted result, never a preview alone."""
    _asset(name)
    check(isinstance(rec,dict) and rec.get("status") in ("kept","applied"),"未确认。")
    digest=rec["sha256"]
    check(_HASH.fullmatch(digest) and _HASH.fullmatch(rec["source_raw"]),"原图摘要异常。")
    target,raw,png,key=old.locate(name,digest)
    check(sha256(raw)==rec["source_raw"],"旧版原图封装变化。")
    rows=rec["rows"]
    check(isinstance(rows,list) and all(isinstance(r,dict) for r in rows),"旧版文字证据无效。")
    edited=None
    if rec["status"]=="applied":
        from PIL import Image
        check(rows and rec.get("preview",rec["approved"])==rec["approved"],"未找到旧版确认信息。")
        edited=old.png(rec["approved"]).read_bytes()
        now=encode_image(edited,key is not None,key)
        check(now!=raw and sha256(now)==rec["written"] and target.read_bytes()==now,
              "旧版副本、确认图和写入摘要不一致。")
        with Image.open(io.BytesIO(png),formats=("PNG",)) as a,Image.open(io.BytesIO(edited),formats=("PNG",)) as b:
            check(a.size==b.size and not getattr(b,"is_animated",False),"旧版成品尺寸不匹配。")
            b.verify()
        check(not _quality(png,edited,rows,"pending")["block"],"旧图现未通过像素复核。")
    else:
        check(target.read_bytes()==raw,"旧版保留图发生变化。")
    return raw,png,edited


def _matches(terms,record):
    if not terms or record["status"]=="kept":
        return True
    return all(isinstance(r.get("text"),str) and isinstance(r.get("target",""),str)
               and not missing_terms(r["text"],r.get("target",""),terms) for r in record["rows"])


def _examine(old,current,name,rec,own,terms):
    if name in own:
        record=own[name]
        return ("inherited" if _receipt(record,name,current) else "existing"),None
    try:
        raw,png,edited=_verified(old,name,rec)
        if not _matches(terms,rec):
            return "conflict",None
    except _RECOVERABLE:
        return "invalid",None
    try:
        target,original,decoded,key=current.locate(name,rec["sha256"])
        if original!=raw or decoded!=png:
            return "changed",None
    except _RECOVERABLE:
        return "changed",None
    try:
        if target.read_bytes()!=raw:
            return "copy_changed",None
    except OSError:
        return "copy_changed",None
    result=encode_image(edited,key is not None,key) if edited else raw
    if edited and rec["written"]!=sha256(result):
        return "changed",None
    return "reuse",(target,raw,png,edited,result)


def _identity(old,current):
    left,right=project_identity(old.source),project_identity(current.source)
    if not same_project(left,right):
        return ""
    return _token([old.identity,current.identity,left,right,str(old.work),str(current.work)])


def _summary(name,record):
    if not isinstance(record,dict):
        return ""
    if record.get("status")=="kept":return "保留原图"
    rows=record.get("rows")
    if not isinstance(rows,list):return ""
    targets=[r.get("target") for r in rows if isinstance(r,dict) and isinstance(r.get("target"),str) and r["target"]]
    return ("、".join(targets)[:120] or "旧版确认图")


def assess(old_work,work,dest,*,terms=None):
    """No file or decision is created in either work during preview."""
    groups={k:[] for k in GROUPS}
    plan=dict(groups=groups,tokens={},captions={})
    terms=glossary(terms)
    with _pair(old_work,work,dest) as (old,current):
        if not old:return plan
        identity=_identity(old,current)
        if not identity:
            groups["different_project"].append("无法确认同一游戏的两个版本")
            return plan
        own=_decisions(current)
        previous=_decisions(old)
        for name,rec in sorted(previous.items()):
            group,_=_examine(old,current,name,rec,own,terms)
            groups[group].append(name)
            plan["captions"][name]=_summary(name,rec)
            if group=="reuse":
                plan["tokens"][name]=_token([identity,name,rec])
    return plan


def _receipt(rec,name,store):
    if not isinstance(rec,dict) or not isinstance(rec.get("version_origin"),dict):
        return False
    origin=rec["version_origin"]
    return (isinstance(origin.get("batch"),str) and type(origin.get("date"))==int
            and rec.get("version_digest")==_token([store.identity,name,{k:v for k,v in rec.items() if k!="version_digest"}]))


def _record(current,old,name,rec,batch):
    status=rec["status"]
    record=dict(sha256=rec["sha256"],source_raw=rec["source_raw"],status=status,rows=rec["rows"],
                version_origin=dict(work=str(old.work),batch=batch,date=time.time_ns()))
    if status=="applied":
        record.update(approved=rec["approved"],preview=rec["approved"],written=rec["written"])
    record["version_digest"]=_token([current.identity,name,record])
    return record


def transfer(old_work,work,dest,*,expected,terms=None):
    """Check every selection twice. Each committed item has its own recovery journal."""
    result=dict(applied=[],kept=[],batch=uuid4().hex)
    if not expected:
        return result
    check(isinstance(expected,dict) and all(isinstance(k,str) and isinstance(v,str) for k,v in expected.items()),
          "未找到已核对的候选。")
    terms=glossary(terms)
    with _pair(old_work,work,dest) as (old,current):
        check(old is not None,"旧版已没有贴图决定。")
        identity=_identity(old,current)
        check(identity,"无法证明属于同一游戏。")
        choices=_decisions(current)
        previous=_decisions(old)
        for name,token in expected.items():
            rec=previous.get(name)
            check(rec and token==_token([identity,name,rec]) and _examine(old,current,name,rec,choices,terms)[0]=="reuse",
                  "贴图来源、用词、决定或成品已变化，请重新比较。")
        current.state.mkdir(exist_ok=True)
        current.validate()
        for name in expected:
            rec=previous[name]
            check(_examine_identity(old,current,previous,choices),"复核期间记录变化，请重新比较。")
            group,data=_examine(old,current,name,rec,choices,terms)
            check(group=="reuse","图片已变化，剩余项目未写入。")
            target,raw,png,edited,image=data
            current.store_png(png)
            record=_record(current,old,name,rec,result["batch"])
            if edited:
                current.store_png(edited)
                current.replace(choices,name,rec["sha256"],target,raw,image,record)
            else:
                current.record(choices,name,record)
            check(target.read_bytes()==image and _decisions(current).get(name)==record,"贴图决定复验失败。")
            result[record["status"]].append(name)
    return result


def _examine_identity(old,current,previous,choices):
    return _decisions(old)==previous and _decisions(current)==choices


def _last(store,choices):
    entries=[(rec["version_origin"]["date"],rec["version_origin"]["batch"],name) for name,rec in choices.items()
             if _receipt(rec,name,store)]
    if not entries:
        return []
    batch=max(entries)[1]
    return [name for _,b,name in entries if b==batch]


def last_batch(work,dest):
    store=_store(work,dest)
    return _last(store,_decisions(store))


def undo(work,dest):
    """Only the latest inherited decisions, even without a current OCR report."""
    store=_store(work,dest)
    with texture_access(store.dest,inspect_only=True):
        choices=_decisions(store)
        names=_last(store,choices)
        check(names,"没有仍可撤回的贴图沿用，或记录已被另行修改。")
        for name in names:
            _verified(store,name,choices[name])
        for name in names:
            rec=choices[name]
            check(choices==_decisions(store),"本版记录发生变化，已停止撤回。")
            target,raw,_,_=store.locate(name,rec["sha256"])
            now=target.read_bytes()
            if rec["status"]=="applied":
                check(sha256(now)==rec["written"],"本版贴图已有新修改。")
                store.replace(choices,name,rec["sha256"],target,now,raw,None)
            else:
                check(now==raw,"本版保留图已有新修改。")
                store.record(choices,name,None)
            check(target.read_bytes()==raw and name not in _decisions(store),"复原校验失败。")
    return names

