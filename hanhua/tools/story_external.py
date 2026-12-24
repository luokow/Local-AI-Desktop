"""Unity/XUnity and Ren'Py adapters for the local story review window."""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
from types import SimpleNamespace

from game_texture_files import texture_access
import local_qwen
import review_quality
import story_changes as changes
import story_context as sc
import story_formats as fmt
import story_review as sr
import translation_memory as tm

require=fmt.require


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
    work=base/"story"/tm.fingerprint([engine,str(source),str(dest)])[:32]
    require(work.resolve()==work and all(not work.is_relative_to(root) and not root.is_relative_to(work)
            for root in (dest,source)),"审校记录必须与游戏分开存放。")
    work.mkdir(parents=True,exist_ok=True)
    st=ScriptState(engine,source,dest,fmt.secure(work,folder=True),inputs,targets)
    if sr._owned(st,changes.JOURNAL).exists():
        changes.recover(st)
    with texture_access(dest,inspect_only=True):
        st.load()
    return st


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

    def load(self):
        from rm_text_review import _atomic_json
        self.source_hashes={k:fmt.digest(p) for k,p in self.inputs.items()}
        current=self._destination_hashes()
        if not self.review_path.exists():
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
            r["voice"]=hints.get(r["speaker"],"")
            pair=sc.address_pair(source,text)
            r["forms"]=calls.get((r["speaker"],pair[0]),{}) if pair else {}
            r["flags"]=list(dict.fromkeys(sc.flags(source,text)+tm.warnings(source,text)))
            if len(r["forms"])>1:
                r["flags"].append(sc.FORM)
            r["signature"]=tm.fingerprint([identity,r])
        return dict(version=sr.VERSION,identity=identity,rows=rows,voices=voices,relations=relations,
                    counts=dict(total=len(rows),protected=sum(r["protected"] for r in rows),
                                priority=sum(bool(r["flags"]) and not r["protected"] for r in rows)))

    @staticmethod
    def make_edit(row,text,*,lock,note):
        return dict(source=row["source"],target=text,location=row["location"],locked=lock,note=note)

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
