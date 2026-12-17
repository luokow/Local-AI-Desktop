"""Read original and translated game text without running game code.

Unity dictionaries and Ren'Py generated filters are global lookups. Only actual
Ren'Py statements have positions, speakers and adjacent dialogue.
"""
from __future__ import annotations

import ast
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re

from game_texture_files import linked
import renpy_text as rp
import story_context as sc
import story_names
import story_semantics
import translation_memory as tm

OVERLAY="game/tl/localai_compiled/localai_compiled_filter.rpy"
MANIFEST="LocalAI-翻译结果.json"
DICTIONARIES=("00_preextract.txt","01_filled.txt","08_unmatched.txt")
_JA=re.compile(r"[ぁ-ゖァ-ヺ]")
_MARK=re.compile(r"\[\[|\{\{|\[[^\[\]\r\n]*\]|\{[^{}\r\n]*\}|<[^<>\r\n]+>|"
                 r"\\(?:\w+(?:\[[^\]]*\])?|.)|%(?:\([^)]+\))?[-+.\d$]*[a-zA-Z%]|"
                 r"[\[\]{}<>\\%\r\n\t\u2028\u2029\x85\ue000-\uf8ff]")
_FONT=re.compile(r"\{font=fonts/localai/NotoSansCJKsc-Regular\.otf\}([^{}]+)\{/font\}")
_MAP=re.compile(r"^    _localai_(compiled_map|ui) = json\.loads\(([^\r\n]+)\)\r?$",re.M)
_BAD_LITERAL=re.compile(r"[\0-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff\ufffd]")
_LABEL_NAME=re.compile(r"^\s*label\s+([A-Za-z_]\w*)\s*(?:\([^)]*\))?\s*:\s*(?:#.*)?$")
_JUMP=re.compile(r"^\s*jump\s+([A-Za-z_]\w*)\s*(?:#.*)?$")
_TRANSFER=re.compile(r"^\s*(?:jump|call)\s+([A-Za-z_]\w*)\b")
_RETURN=re.compile(r"^\s*return\s*(?:#.*)?$")
_VISUAL=re.compile(r"^\s*(?:scene|with)(?:\s|$)")
_QUESTION=re.compile(r"(?:[?？]|(?:ですか|ますか|でしょうか|なのか|のか|か)[。！!」』\s]*$)")
_AFFIRM=re.compile(r"^[「『\s]*(?:うん|はい|ええ|そう(?:だ|です|だよ|ですね|ね)?)(?:[、，,。！!」』\s]|$)")


def require(test,msg="游戏文本或译表已变化，未写回。请重新打开剧情审校。"):
    if not test:
        raise ValueError(msg)


def secure(path,*,folder=False):
    require(not linked(path) and path.resolve()==path and
            (path.is_dir() if folder else path.is_file() and path.stat().st_nlink==1),
            "无法确认独立文件或目录，请核对链接、缺失文件和游戏副本。")
    return path


def digest(path):
    with secure(path).open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def _scripts(root):
    game=secure(root/"game",folder=True)
    def fail(exc):
        raise exc
    found={}
    for folder,dirs,files in os.walk(game,onerror=fail):
        dirs[:]=sorted(d for d in dirs if d.casefold() not in ("tl","saves","cache"))
        for d in dirs:
            secure(Path(folder)/d,folder=True)
        for name in sorted(files):
            if name.lower().endswith(".rpy"):
                path=secure(Path(folder)/name)
                found[path.relative_to(root).as_posix()]=path
    return found


def renpy_receipt(source,*,manual):
    return dict(engine="renpy",source=str(source.resolve()),origin="manual" if manual else "machine",
                scripts={name:digest(path) for name,path in _scripts(source).items()})


def inventory(engine,source,dest):
    """Return immutable inputs and the only files eligible for a transaction."""
    secure(source,folder=True)
    secure(dest,folder=True)
    if engine=="unity":
        import unity_xuat as xu
        folder=secure(xu.text_dir(source),folder=True)
        require(source==dest and ((source/"UnityPlayer.dll").is_file() or
                (source/"GameAssembly.dll").is_file() or any(p.is_dir() for p in source.glob("*_Data"))),
                "请选含有 Unity 数据和 XUnity 简中词典的游戏根目录。")
        inputs,targets={},{}
        for path in xu.dictionary_paths(folder):
            (targets if path.name in DICTIONARIES else inputs)[path.name]=secure(path)
        require(targets,"未找到 Local AI 生成的 Unity 简中词典。请先在 Unity 汉化流程中填字。")
        return inputs,targets
    require(engine=="renpy" and not (dest.is_relative_to(source) or source.is_relative_to(dest)),
            "请同时选择 Ren’Py 原作和独立的简中副本。")
    inputs=_scripts(source)
    secure(dest/"game",folder=True)
    targets={name:secure(dest/name) for name in inputs}
    if os.path.lexists(dest/OVERLAY):
        require(not os.path.lexists(source/OVERLAY),"原作已包含汉化层，请使用未汉化的原作。")
        targets[OVERLAY]=secure(dest/OVERLAY)
    require(targets and (dest/MANIFEST).is_file(),"未找到简中副本的脚本或 Local AI 翻译结果，请先汉化。")
    inputs[MANIFEST]=secure(dest/MANIFEST)
    return inputs,targets


def _literal(text):
    return not _BAD_LITERAL.search(text) and all(
        token not in ("[","]","{","}","<",">") for token in _MARK.findall(text))


def check_text(row,text):
    source=row["source"]
    from local_qwen import payload_problem
    require(not payload_problem(source,text),"正文长度、重复内容或返回格式异常，已阻止写回。")
    require(_literal(text) and _MARK.findall(source)==_MARK.findall(text),
            "候选改变了变量、标签、转义或换行，已阻止写回。")
    if row["format"]=="xuat":
        require(not re.search(r"//|^\s*(?:#|r:|sr:)",text),"候选包含 Unity 词典指令或注释。")


def _row(fmt,name,line,src,dst,*,speaker="",owner="",choice=False,reason="",auto=False):
    global_text=fmt!="rpy"
    loc=dict(file=name,index=line,owner=owner,choice=choice)
    key=tm.fingerprint([fmt,name,src,None if global_text else line])
    display=f"{name} · {owner}"+(f" · 第 {line} 行" if line else "")
    if not reason and (not dst.strip() or src==dst):
        reason="等待首译"
    if not reason and (not _literal(src) or not _literal(dst) or _MARK.findall(src)!=_MARK.findall(dst)):
        reason="现译的标签、变量或格式待核"
    return dict(id=key,format=fmt,file=name,location=loc,place=display,speaker=speaker,label=speaker,
                source=src,translation=dst,kind="choice" if choice else "message",previous=[],following=[],
                action="",action_label="",action_reason="",role_terms={},participants={},ambiguous_voice=False,
                global_text=global_text,auto_allowed=bool(auto and not global_text),protection=reason)


def _renpy_info(st):
    manifest=json.loads(st.inputs[MANIFEST].read_text("utf-8-sig"))
    require(isinstance(manifest,dict) and manifest.get("schema_version")==1 and isinstance(manifest.get("items"),list),
            "无法识别副本的翻译结果。")
    info=manifest.get("story")
    if info is not None:
        require(isinstance(info,dict) and info.get("engine")=="renpy" and info.get("origin") in ("machine","manual")
                and Path(info.get("source",""))==st.source and
                info.get("scripts")=={k:v for k,v in st.source_hashes.items() if k!=MANIFEST},
                "原作脚本或来源与这份副本不符，请核对版本。")
    elif st.dest!=st.source.with_name(st.source.name+"-简中"):
        raise ValueError("旧副本缺少来源记录，只能核对原作旁的同名 -简中 副本。")
    table={}
    for item in manifest["items"]:
        if isinstance(item,dict) and isinstance(item.get("source"),str) and isinstance(item.get("translation"),str):
            key=item["source"]
            table[key]=None if key in table and table[key]!=item["translation"] else item["translation"]
    return table,(info or {}).get("origin","legacy")


def _guard(source,translation,table,origin):
    if origin=="manual":
        return "首译来自人工提供的译表"
    if source not in table or table[source]!=translation:
        return "存在另行改译或缺少首译记录"
    return ""


def _plain(st,name,table,origin,definitions):
    try:
        raw,_=rp._read_rpy(st.inputs[name])
        target,_=rp._read_rpy(st.targets[name])
    except UnicodeError:
        require(digest(st.targets[name])==st.source_hashes[name],
                "脚本编码有变化，请先核对这一份副本。")
        return
    src=raw.splitlines(keepends=True)
    dst=target.splitlines(keepends=True)
    mismatch=f"{name} 的脚本结构与原作不符，已停止对齐。"
    require(len(src)==len(dst),mismatch)
    positions={loc.line:loc for loc in rp.script_locations(st.inputs[name],src)}
    previous=None
    label=""
    base_indent=None
    for i,(left,right) in enumerate(zip(src,dst),1):
        if label and base_indent is None and left.strip() and not left.lstrip().startswith("#"):
            base_indent=_indent(left)
        loc=positions.get(i)
        if not loc:
            require(left==right,mismatch)
            if left.startswith("define"):
                story_names.declaration(left,definitions)
            if rp.LABEL.match(left):
                label=left.strip().split("#",1)[0].strip().rstrip(":")
                base_indent=None
            if left.strip() and not left.lstrip().startswith("#"):
                previous=None
            continue
        before=rp.STRING_LINE.fullmatch(left)
        after=rp.STRING_LINE.fullmatch(right)
        require(before and after and before["prefix"]==after["prefix"] and before["suffix"]==after["suffix"],mismatch)
        text=rp._literal(after["literal"])
        require(text is not None,mismatch)
        who=before["prefix"].strip()
        if (not _JA.search(rp.TAGS.sub("",loc.source)) or who.startswith("$") or
                who in ("text","centered","extend","nvl","window","renpy")):
            previous=None
            continue
        row=_row("rpy",name,i,loc.source,text,speaker=who if not loc.choice else "",
                 choice=loc.choice,owner=label,auto=origin=="machine",
                 reason=_guard(loc.source,text,table,origin))
        indent=left[:len(left)-len(left.lstrip())]
        if not label or _indent(left)!=base_indent:
            row["branch_local"]=True
        if previous and not loc.choice and previous[0]==indent:
            last=previous[1]
            last["following"]=[sc._turn(row)]
            row["previous"]=[sc._turn(last)]
        previous=None if loc.choice else (indent,row)
        yield row


def _indent(line):
    return len(line[:len(line)-len(line.lstrip())].expandtabs(4))


def _bridge_candidates(st, rows, continuations):
    """Yield statically unambiguous question-and-answer row pairs.

    Ren'Py scripts are code.  This reader accepts only a direct label body or
    one bare ``jump`` into a uniquely defined label.  It deliberately ignores
    calls, conditions, menus and every statement other than scene/with.
    """
    by_location={(row["file"],row["location"].get("index")):row for row in rows
                 if row.get("format")=="rpy"}
    scripts={name:path for name,path in st.inputs.items() if name.endswith(".rpy")}
    parsed={}
    labels=defaultdict(list)
    predecessor={}
    incoming=defaultdict(int)
    unsafe_target=set()
    dynamic=False
    for name,path in scripts.items():
        try:
            text,_=rp._read_rpy(path)
        except UnicodeError:
            dynamic=True
            continue
        lines=text.splitlines(keepends=True)
        starts=[]
        for number,line in enumerate(lines,1):
            if match:=_LABEL_NAME.match(line):
                starts.append((number,match[1],_indent(line)))
        for n,(start,label,base) in enumerate(starts):
            end=starts[n+1][0] if n+1<len(starts) else len(lines)+1
            part=(name,start,end,base)
            labels[label].append(part)
            if n:
                predecessor[(name,start)]=(name,starts[n-1][0],start,starts[n-1][2])
        for line in lines:
            if re.search(r"^\s*(?:(?:jump|call)\s+expression\b|(?:\$\s*)?renpy\.(?:jump|call)\s*\()",line):
                dynamic=True
            if target:=_TRANSFER.match(line):
                if _JUMP.match(line):
                    incoming[target[1]]+=1
                else:
                    unsafe_target.add(target[1])
        parsed[name]=lines
    unique={label:parts[0] for label,parts in labels.items() if len(parts)==1}

    def direct(part):
        name,start,end,base=part
        lines=parsed[name]
        first=None
        for number in range(start+1,end):
            line=lines[number-1]
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if _indent(line)<=base:
                return None
            first=_indent(line)
            break
        if first is None:
            return None
        return name,start,end,first

    def next_item(name,stop,base,from_line):
        lines=parsed[name]
        visual=False
        for number in range(from_line+1,stop):
            line=lines[number-1]
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if _indent(line)!=base:
                return None
            if row:=by_location.get((name,number)):
                return ("row",row,visual)
            if _VISUAL.match(line):
                visual=True
                continue
            if jump:=_JUMP.match(line):
                return ("jump",jump[1],visual)
            return None
        return None

    def target_row(label):
        part=unique.get(label)
        if (dynamic or not part or incoming[label]!=1 or label in unsafe_target or not _sealed_entry(part)
                or not (body:=direct(part))):
            return None
        name,start,end,base=body
        item=next_item(name,end,base,start)
        return item[1] if item and item[0]=="row" else None

    def _sealed_entry(part):
        """A label after a fall-through block has more than the jump entry."""
        name,start,_,_=part
        old=predecessor.get((name,start))
        if old is None:
            return True
        body=direct(old)
        if not body:
            return False
        old_name,_,old_end,base=body
        lines=parsed[old_name]
        last=None
        for number in range(old_end-1,body[1],-1):
            line=lines[number-1]
            if line.strip() and not line.lstrip().startswith("#"):
                last=line
                break
        return bool(last and _indent(last)==base and (_RETURN.match(last) or _JUMP.match(last)))

    paired=set()
    for label,part in unique.items():
        if not (body:=direct(part)):
            continue
        name,start,end,base=body
        for number in range(start+1,end):
            question=by_location.get((name,number))
            if question is None or _indent(parsed[name][number-1])!=base:
                continue
            # The answer may finish a scene. Keep this edge separate from
            # ordinary adjacency: a jump never supplies a default speaker.
            if (question["kind"]=="message" and not question["following"]
                    and (edge:=next_item(name,end,base,number)) and edge[0]=="jump"
                    and (entry:=target_row(edge[1])) and entry["kind"]=="message"):
                continuations[question["id"]]=entry["id"]
            if question["kind"]!="message" or not _QUESTION.search(question["source"]):
                continue
            item=next_item(name,end,base,number)
            if not item:
                continue
            if item[0]=="row" and not item[2]:
                continue
            answer=target_row(item[1]) if item[0]=="jump" else item[1]
            if (answer and answer["kind"]=="message" and len(answer["source"])<=96
                    and (_AFFIRM.match(answer["source"]) or story_names.named_reply(question,answer))
                    and answer["id"] not in paired):
                paired.add(answer["id"])
                yield question,answer


def _annotate_bridges(st, rows):
    named=[]
    continuations={}
    for question,answer in _bridge_candidates(st,rows,continuations):
        if story_names.named_reply(question,answer):
            named.append((question,answer))
            continue
        # The question is evidence for a manual decision only.  It must not
        # expand automatic write authority, even if the answer later changes.
        answer["bridge"]={**sc._turn(question),"place":question["place"]}
        answer["auto_allowed"]=False
    return named,continuations


def _pairs(pairs):
    result={}
    for key,value in pairs:
        require(key not in result and isinstance(value,str),"汉化层含重名或异常条目。")
        result[key]=value
    return result


def _filter(text):
    prefix="# Generated by Local AI. The original .rpyc files are not modified."
    matches=list(_MAP.finditer(text))
    require(text.startswith(prefix) and [m[1] for m in matches] in (["compiled_map"],["compiled_map","ui"]),
            "未识别到 Local AI 生成的编译版翻译层。")
    maps=[]
    for item in matches:
        try:
            literal=ast.literal_eval(item[2])
            require(isinstance(literal,str))
            parsed=json.loads(literal,object_pairs_hook=_pairs)
        except (ValueError,SyntaxError,TypeError,RecursionError) as exc:
            raise ValueError("编译版翻译层的译表已改变，停止读取。") from exc
        require(isinstance(parsed,dict))
        maps.append(parsed)
    # Reject edited Python, additional assignments or a different filter.
    # Compare against the generator itself, never import the game's script.
    from renpy_compiled import _overlay
    ui=maps[1] if len(maps)>1 else {}
    original_ui={k:_FONT.sub(r"\1",v) for k,v in ui.items()}
    normal=text.replace("\r\n","\n")
    require(any(normal==_overlay(maps[0],original_ui,language=lang) for lang in (None,"english")),
            "编译版翻译层结构或界面词已经改变，请先核对。")
    return matches[0],maps[0],ui


def _compiled(path,table,origin):
    from renpy_compiled import _with_cjk_font
    _,mapping,ui=_filter(rp._read_rpy(path)[0])
    for src,rendered in mapping.items():
        if not _JA.search(rp.TAGS.sub("",src)):
            continue
        text=_FONT.sub(r"\1",rendered)
        reason=_guard(src,text,table,origin)
        if src in ui or _with_cjk_font(text)!=rendered:
            reason="界面词或自定义字体"
        yield _row("filter",OVERLAY,0,src,text,owner="共享译文",reason=reason)


def _unity(st):
    import unity_xuat as xu
    terms=xu.parse_xuat(st.inputs["00_terms.txt"]) if "00_terms.txt" in st.inputs else {}
    # Match terms by possible first character. A large local glossary should
    # not trigger a scan of every term for every dialogue line.
    by_letter=defaultdict(list)
    for term in terms:
        if term:
            by_letter[term[0]].append(term)
    records=defaultdict(list)
    trimmed=set()
    scoped=False
    # Variant tables can dwarf the editable dialogue. Identify the keys we
    # can change first, then scan ALL files in load order for aliases, scope
    # directives and conflicting definitions, without decoding unrelated values.
    wanted=set()
    for path in st.targets.values():
        wanted.update(xu.parse_xuat(secure(path)))
    for path in xu.dictionary_paths(xu.text_dir(st.source)):
        secure(path)
        for i,line in enumerate(path.read_text("utf-8-sig").splitlines(),1):
            if not line or line.lstrip().startswith(("#","//")):
                if re.match(r"^\s*#\s*(?:set|unset|enable|disable)\b",line,re.I):
                    scoped=True
                continue
            pair=xu.xuat_split(line)
            if not pair or pair[0].lstrip().startswith(("r:","sr:")):
                continue
            src=xu.xuat_unescape(pair[0])
            if src not in wanted:
                if line[0].isspace():
                    alias=xu.xuat_unescape(pair[0].lstrip())
                    if alias in wanted:
                        trimmed.add(alias)
                continue
            if _JA.search(src):
                dst=xu.xuat_unescape(pair[1])
                # The in-game static table trims the whole line BEFORE the
                # split. An indented key can hide another file's plain key.
                # Whitespace before '=' is inside the line and is retained.
                if line.strip()!=line:
                    trimmed.add(src)
                    trimmed.add(xu.xuat_unescape(pair[0].lstrip()))
                records[src].append((path.name,i,dst,xu.xuat_escape(src)==pair[0] and xu.xuat_escape(dst)==pair[1]))
    for src,items in records.items():
        candidates=[entry for entry in items if entry[0] in DICTIONARIES]
        if not candidates:
            continue
        name,line,text,_=items[-1]
        reason=""
        if scoped:
            reason="词典含场景或范围指令，需在游戏内核对"
        elif src in trimmed:
            reason="词典行首尾空白使游戏读法或同名键不确定"
        elif any(k in src for char in set(src) for k in by_letter.get(char,())):
            reason="Unity 词表已有指定用词"
        elif (len(set(e[0] for e in items))!=len(items) or len({e[2] for e in items})!=1 or
              any(not entry[3] or entry[0] not in DICTIONARIES for entry in items)):
            reason="重复键、其他词典决定或自定义转义"
        row=_row("xuat",name,line,src,text,owner="共享译文",reason=reason)
        # A dump and its numbered mirror can agree on a poor translation.
        # Keep the write lock. Never pick one of several conflicting readings.
        if (not scoped and src not in trimmed and len({e[2] for e in items})==1
                and all(e[3] for e in items) and src in xu.UI_REFERENCES
                and not any(k in src for k in terms if k)
                and (hint:=xu.ui_review_hint(src,text))):
            row["ui_hint"]=hint
            row["ui_reason"]=xu.ui_review_reason(src)
        yield row


def collect(st):
    if st.engine=="unity":
        return list(_unity(st))
    table,origin=_renpy_info(st)
    rows=[]
    definitions={}
    for name,path in st.targets.items():
        if name==OVERLAY:
            rows.extend(_compiled(path,table,origin))
        else:
            rows.extend(_plain(st,name,table,origin,definitions))
    named,continuations=_annotate_bridges(st,rows)
    story_names.annotate(rows,definitions,answer_to=story_semantics._answer_to)
    story_names.renpy_spelling_conflicts(rows,{k for k,v in definitions.items() if v==""})
    story_names.renpy_references(rows,named)
    story_names.renpy_introductions(rows,definitions,continuations)
    return rows


def patch(before,updates):
    """Keep BOM, line endings, script syntax, comments and UI maps untouched."""
    bom=before.startswith(b"\xef\xbb\xbf")
    text=before.decode("utf-8-sig")
    if updates[0][0]["format"]=="filter":
        from renpy_compiled import _with_cjk_font
        match,mapping,_=_filter(text)
        for r,value in updates:
            require(mapping.get(r["source"])==_with_cjk_font(r["translation"]))
            mapping[r["source"]]=_with_cjk_font(value)
        encoded=repr(json.dumps(mapping,ensure_ascii=False,separators=(",",":")))
        result=text[:match.start(2)]+encoded+text[match.end(2):]
    else:
        lines=text.splitlines(keepends=True)
        for row,value in updates:
            n=row["location"]["index"]-1
            line=lines[n]
            if row["format"]=="rpy":
                match=rp.STRING_LINE.fullmatch(line)
                require(match and rp._literal(match["literal"])==row["translation"])
                lines[n]=match["prefix"]+rp._quote(value)+match["suffix"]
            else:
                import unity_xuat as xu
                pair=xu.xuat_split(line.rstrip("\r\n"))
                require(pair and [xu.xuat_unescape(p) for p in pair]==[row["source"],row["translation"]])
                lines[n]=pair[0]+"="+xu.xuat_escape(value)+line[len(line.rstrip("\r\n")):]
        result="".join(lines)
    return result.encode("utf-8-sig" if bom else "utf8")
