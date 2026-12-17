"""Unity/XUnity and Ren'Py adapters for the local story review window."""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

from game_texture_files import texture_access
import local_qwen
import review_quality
import story_changes as changes
import story_context as sc
import story_formats as fmt
import story_names
import story_review as sr
import translation_memory as tm

require=fmt.require


def _character_context(rows, people):
    """Apply only unambiguous explicit cards to external-engine story rows."""
    from character_memory import _contains, profile

    cards=[]
    for raw in people.values():
        try:
            card=profile(**raw)
        except (TypeError,ValueError):
            continue
        # A carried card has no valid new-edition voice/mention anchor yet.
        # Do not let “私=我” or an @ short alias become a rule for every
        # speaker.  Only the card's full original name is usable until a
        # person explicitly binds a new position.
        cards.append((card,[(card["source"],card["target"],card["previous"])]))
    for row in rows:
        hits=[]
        for card,rules in cards:
            terms={source:target for source,target,_ in rules
                   if _contains(row["source"],source,name=True)}
            if terms:
                hits.append((card,terms))
        # The same Japanese spelling can name different people.  Do not select
        # a profile merely because one text occurrence happens to match it.
        if len(hits)!=1:
            continue
        card,terms=hits[0]
        # A name occurring in dialogue is a mention, not evidence that this
        # character is speaking.  External formats do not yet carry a newly
        # confirmed voice anchor, so keep the normal speaker/voice analysis.
        row["character_mentions"]=[card["id"]]
        row["role_terms"]=terms


def _parallel_lines(rows):
    """A literal line inside another entry is evidence, dictionary order is not."""
    by_src={row["source"]:row for row in rows if row["format"]=="xuat"}
    for longer in by_src.values():
        src,dst=longer["source"].splitlines(),longer["translation"].splitlines()
        if len(src)<2 or len(src)!=len(dst):
            continue
        for index,(line,text) in enumerate(zip(src,dst)):
            single=by_src.get(line)
            if not single or len(line)<7 or len(line)>100 or sc._ADDRESS.search(line):
                continue
            if index and re.search(r"(?:君|キミ|貴方|あなた|お前)(?:と|が|を|に|は|の)[、…\s]*$",src[index-1]):
                continue
            original=single["translation"]
            def pronouns(t):
                return set(re.findall(r"[你您我他她](?!们?的)",t.replace("您","你")))
            a,b=pronouns(original),pronouns(text)
            if (a==b or "你" not in a|b or len(a)>1 or len(b)>1 or not text.strip()
                    or not original.strip() or line==text or original==line):
                continue
            single.setdefault("parallel_reading",dict(text=text,place=longer["place"]))


def candidate(engine,source):
    if engine=="unity":
        return source
    return source.with_name(source.name+"-简中")


def ready(engine,source,copy=None):
    """Fast existence check for the planner. A full check runs when opening."""
    source=Path(source)
    if engine=="unity":
        import unity_xuat as xu
        return any((xu.text_dir(source)/name).is_file() for name in fmt.DICTIONARIES)
    if engine=="renpy":
        dest=copy or candidate(engine,source)
        return (dest/fmt.MANIFEST).is_file() and (dest/"game").is_dir() and dest!=source
    return False


def open_state(engine,source,copy=None,*,work_root=None):
    source=Path(source).absolute()
    dest=Path(copy).absolute() if copy else candidate(engine,source)
    inputs,targets=fmt.inventory(engine,source,dest)
    work_root=work_root or os.environ.get("LOCAL_AI_HANHUA_WORK_ROOT")
    base=(Path(work_root) if work_root else Path(__file__).resolve().parents[1]/"work").absolute()
    work=record_path(base/"story",engine,source,dest)
    require(work.resolve()==work and all(not work.is_relative_to(root) and not root.is_relative_to(work)
            for root in (dest,source)),"审校记录必须与游戏分开存放。")
    work.mkdir(parents=True,exist_ok=True)
    st=ScriptState(engine,source,dest,fmt.secure(work,folder=True),inputs,targets)
    if sr._owned(st,changes.JOURNAL).exists():
        changes.recover(st)
    with texture_access(dest,inspect_only=True):
        st.load()
    return st


def record_path(folder,engine,source,dest):
    return folder/tm.fingerprint([engine,str(source),str(dest)])[:32]


class ScriptState:
    """Only discovered files can be targeted, including on crash recovery."""
    def __init__(self,engine,source,dest,work,inputs,targets):
        self.engine,self.source,self.dest,self.work=engine,source,dest,work
        self.inputs,self.targets=inputs,targets
        self.names={tm.fingerprint(name)+".dat":path for name,path in targets.items()}
        self.review_path=sr._owned(self,"剧情改译.json")
        self.owner=[engine,str(source),str(dest),str(work)]

    def story_target(self,name):
        require(isinstance(name,str) and name in self.names,"目标不在本作可改译文件内。")
        return fmt.secure(self.names[name])

    def _destination_hashes(self):
        return {k:fmt.digest(path) for k,path in self.names.items()}

    def load(self,*,readonly=False):
        from rm_text_review import _atomic_json
        self.source_hashes={k:fmt.digest(p) for k,p in self.inputs.items()}
        current=self._destination_hashes()
        if not self.review_path.exists():
            require(not readonly,"旧版没有剧情改译记录。请核对旧版目录及当时的工作区。")
            _atomic_json(self.review_path,dict(version=1,owner=self.owner,dest_hashes=current,
                                               overrides={},story_undo=[]))
        raw=self.review_path.read_bytes()
        state=json.loads(raw)
        require(isinstance(state,dict) and state.get("version")==1 and state.get("owner")==self.owner and
                isinstance(state.get("overrides"),dict) and isinstance(state.get("story_undo"),list),
                "这份剧情记录与当前游戏不匹配。")
        # Reopening is allowed after catch-up translation. Each undo still
        # compares its own full-file revisions, and prior choices stay locked.
        state["dest_hashes"]=current
        self.state,self._revision=state,changes._hash(raw)

    def compare_edition(self,previous):
        from story_editions import compare
        return compare(self,previous)

    def accept_edition(self,previous,ids,*,expected):
        from story_editions import accept
        return accept(self,previous,ids,expected=expected)

    def save_character_profiles(self,profiles,*,replace=False):
        """Create or update explicit external-engine cards as one undo batch."""
        return changes.write_profiles(self,profiles,replace=replace)

    def check_story_source(self):
        require(fmt.inventory(self.engine,self.source,self.dest)==(self.inputs,self.targets))
        require(all(fmt.digest(p)==self.source_hashes[k] for k,p in self.inputs.items()),
                "原作、词典或首译记录有变化，未覆盖。")
        require(fmt.digest(sr._owned(self,self.review_path.name))==self._revision,
                "另一窗口已保存改译，请重新打开。")

    def check_review_inputs(self):
        self.check_story_source()
        require(self._destination_hashes()==self.state["dest_hashes"],"译文文件已有其他修改，请重新打开。")

    def story_report(self,terms=None,check=True):
        if check:
            self.check_review_inputs()
        terms=sr._terms() if terms is None else review_quality.glossary(terms)
        rows=fmt.collect(self)
        require(rows,"没有找到可定位的日文对白和选项。该入口仅核对已有日译中结果。")
        require(len({r["id"] for r in rows})==len(rows),"同一原文位置重复，请先核对译表。")
        voices,relations=sc.profiles(rows)
        if self.engine=="unity":
            _parallel_lines(rows)
        _character_context(rows,self.state.get("characters",{}))
        hints=sc.voice_hints(voices,relations)
        calls={(r["speaker"],r["form"]):r["translations"] for r in relations if r["translations"]}
        identity=tm.fingerprint([sr.PROMPT,"script-v1",self.owner,terms])
        for r in rows:
            source,text=r["source"],r["translation"]
            if r["id"] in self.state["overrides"]:
                r["protection"]="已确认的剧情改译"
            elif any(local_qwen.matched_terms(source,terms)):
                r["protection"]="已指定词表"
            elif len(source)+len(text)>3400:
                r["protection"]="长段落请分段核对"
            r["protected"]=bool(r["protection"])
            r.setdefault("voice",hints.get(r["speaker"],""))
            r.setdefault("label",r.get("speaker", ""))
            r.setdefault("role_terms",{})
            pair=sc.address_pair(source,text)
            r["forms"]=calls.get((r["speaker"],pair[0]),{}) if pair else {}
            r["flags"]=list(dict.fromkeys(sc.flags(source,text)+tm.warnings(source,text)))
            if self.engine=="unity":
                import unity_xuat as xu
                if text and not xu.sprites_match(source,text):
                    r["flags"].append(sc.ICON)
                if r.get("parallel_reading"):
                    r["flags"].append(sc.INCONSISTENT)
                if r["protected"] and set(r["flags"]) & {sc.ICON,sc.INCONSISTENT,sc.PERSON,sc.DRIFT,sc.NUMBER,"译文异常"}:
                    r["protected_alert"]=True
            if r.get("ui_hint"):
                if r["protection"] in ("已确认的剧情改译","已指定词表"):
                    r.pop("ui_hint")
                    r.pop("ui_reason")
                else:
                    r["flags"].append("界面用词待核")
            story_names.mark(r)
            if len(r["forms"])>1:
                r["flags"].append(sc.FORM)
            r["signature"]=tm.fingerprint([identity,r])
        return dict(version=sr.VERSION,identity=identity,rows=rows,voices=voices,relations=relations,
                    counts=dict(total=len(rows),protected=sum(r["protected"] for r in rows),
                                priority=sum(sc.priority(r) for r in rows),
                                protected_alerts=sum(bool(r.get("protected_alert")) for r in rows)))

    @staticmethod
    def make_edit(row,text,*,lock,note):
        return dict(source=row["source"],target=text,location=row["location"],locked=lock,note=note,
                    previous=row["translation"])

    def plan_story(self,rows,values):
        by_file=defaultdict(list)
        for r in rows:
            if r["id"] in values:
                by_file[tm.fingerprint(r["file"])+".dat"].append((r,values[r["id"]]))
        before={k:self.story_target(k).read_bytes() for k in by_file}
        after={k:fmt.patch(before[k],updates) for k,updates in by_file.items()}
        return before,after

    def verify_story(self,rows,values):
        # Reread all affected occurrences, including duplicates we did NOT select.
        expected={r["id"]:values.get(r["id"],r["translation"]) for r in rows}
        actual={r["id"]:r["translation"] for r in fmt.collect(self)}
        require(expected==actual and values.keys()<=actual.keys(),"逐项读回与预期不符，正在恢复。")
        if self.engine=="unity":
            import unity_xuat as xu
            game=xu.load_all_maps(xu.text_dir(self.source))
            require(all(game.get(r["source"])==values[r["id"]] for r in rows if r["id"] in values),
                    "有效词典并未采用所选改译，已停止写回。")
        return len(values)


def main(argv=None):
    import tkinter as tk
    from memory_window import configure_style
    from rm_ui_appearance import read_theme
    from story_window import StoryWindow
    parser=argparse.ArgumentParser()
    parser.add_argument("--engine",required=True,choices=("renpy","unity"))
    parser.add_argument("--source",required=True,type=Path)
    parser.add_argument("--review",type=Path)
    args=parser.parse_args(argv)
    win=tk.Tk()
    theme=read_theme()
    configure_style(win,theme)
    owner=SimpleNamespace(root=win,theme=theme,state=None,engine=args.engine,
                          dest=args.review or candidate(args.engine,args.source),
                          load_story=lambda:open_state(args.engine,args.source,args.review))
    StoryWindow(owner,os.environ.get("HANHUA_GAME_REQUEST",""))
    win.mainloop()
    return 0


if __name__=="__main__":
    raise SystemExit(main())
