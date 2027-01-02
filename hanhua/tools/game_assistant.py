"""Read-only game planning, with explicit execution from a local desktop host."""
from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import os
import queue
import re
from pathlib import Path
import subprocess
import sys
import threading
from typing import Any

import game_probe


_INTENTS = (
    ("inherit", ("更新", "新版", "旧版", "沿用", "继承", "迁移")),
    ("rename", ("改名", "译名", "称呼", "角色")),
    ("review_catalog", ("装备", "道具", "技能", "物品", "词条")),
    ("inspect", ("检查", "查漏", "看看", "诊断", "识别", "探查")),
    ("translate", ("汉化", "翻译", "中文", "整作", "全文")),
)
_ACTIVE_LOCK = threading.Lock()
_ACTIVE: set[str] = set()


def wants_story(text):
    if re.search(r"(?:不|不用|无需|别|跳过|先不|不要)(?:再|继续)?(?:查|检查|审校|复核|核对)?(?:全部)?(?:剧情|对白|对话|人物关系)",text):
        return False
    return bool(re.search(r"剧情|对白|对话|人物(?:关系|称呼|口吻)|角色(?:关系|称呼|口吻)|称谓|语气|选项|翻反|主语|漏否定|审校正文",text))


def wants_catalog(text):
    return any(word in text for word in ("装备","道具","技能","物品","词条"))


def include_textures(text):
    if not re.search(r"沿用|继承|迁移|复用",text):
        return False
    if re.search(r"(?:不|别|先不|禁止|无需|不要|不用|排除|跳过|暂缓).{0,9}(?:图|图片|贴图)|(?:贴图|图像|图片|图).{0,7}(?:保留|保持|不|先别|以后|暂缓|除外|自己|手动|另行|再说)|[？?吗]",text):
        return False
    if not re.search(r"贴图|图片|图像",text) and re.search(r"只|仅|(?:继承|沿用|复用|迁移)(?:旧版)?(?:文字|译文|文本|手改|角色|人名|术语|词表)",text):
        return False
    return True


def story_mode(text):
    if not text or view_only(text) or re.search(r"(?:别|不|不用|不要|无需|不想|跳过).{0,5}(?:模型|审校|核译)|只(?:打开|查看|浏览|展示)|人物关系图",text):
        return "view"
    if (not re.search(r"别|不.{0,5}自动|不要|不必|先不|暂不|不许|不能|不改|不写|无需|不用|不做|禁止|禁用|关闭|不想|不需要|只(?!自动)|仅(?!自动)|确认|自己|以后|改天|再说|先看|给我看|能否|如何|怎么|可否|是否|可以吗|[？?吗]",text)
            and re.search(r"自动(?:帮我)?(?:修复|改正|修正|纠正|写回)",text)):
        return "auto"
    return "review"


def _story_check(text):
    return wants_story(text) and re.search(r"审校|校对|复查|复核|检查|查看|只看|看看|核对|核译|翻反|译错|错译|翻错|有没有|有错|问题|怎么样|如何|人物关系|修复|修正|改正|打开|对不对|自动纠正",text)


def compare_story_request(text):
    if re.search(r"(?:别|不|禁止|跳过|无需|不用|不要|排除).{0,6}(?:沿用|继承|迁移|对比|复用|比较|旧版|上一版)",text):
        return False
    if re.search(r"贴图|图片|图像|存档|插件|配置|补丁|材质|字体",text) and not re.search(
            r"改译|手改|译文|对白|剧情|正文|文本|文字|选项",text):
        return False
    return bool(re.search(r"沿用|继承|迁移|复用|对比|比较|核对|找回|保留|带过来",text)
                and re.search(r"旧版|旧译|老版|上一版|上个版本|前一版|手改|改译|新旧版本|两版",text))


def classify(request: str) -> str:
    text = request.strip()
    if re.search(r"(?:别|不|无需|禁止|跳过|不要|不用)(?:再|自动)?(?:沿用|继承|复用|迁移)(?:之前|旧版|老版)",text):
        return "inspect"
    if re.search(r"(?:能不能|可不可以|是否能|是否可以|能否).{0,8}(?:翻译|汉化)|(?:能|可以)(?:汉化|翻译)吗|有没有中文|是否有中文",text):
        return "inspect"
    if _story_check(text) and not re.search(r"改名|改成|改为|旧版|旧译|新版|老版|上一版|上个版本|前一版|两版|沿用|继承|迁移|复用",text):
        initial=re.search(r"(?:把|给|先|重新|直接)?(?:这款|这个|整个)?(?:游戏|整作|整款游戏|全文)(?:先|重新)?(?:汉化|翻译)|(?:汉化|翻译)(?:这个|这款|整个)?(?:游戏|整作|全文)",text)
        if (not initial or re.search(r"翻译错|汉化错|[？?吗]|(?:翻译|汉化)(?:的|后|以后|完了|得|有)|(?:别|不|不要|先不|暂不|不用|无需|只|仅).{0,8}(?:汉化|翻译)|只检查|只查看|不调用模型|不跑模型",text)
                or re.match(r"(?:请|帮我)?(?:检查|核对|复核|看看|查看)",text)):
            return "review_story"
        return "translate"
    if re.search(r"(?:别|不要|不用|无需|不想|不许|先不|暂时不|禁止|不需要).{0,6}(?:汉化|翻译|写入|改动|修改)|只(?:想|是)?(?:看一看|探查|识别|分析|诊断|看看有没有)",text):
        return "inspect"
    if any(word in text for word in ("别翻译", "暂不汉化", "不要汉化", "不要翻译","不翻译","暂不翻译","别汉化","不做修改","不要写入")):
        return "inspect"
    if any(word in text for word in ("只查", "只检查", "仅检查", "不要改", "不改文件", "别改")):
        return "inspect"
    if compare_story_request(text) and re.search(r"旧版|旧译|老版|上一版|上个版本|前一版|新旧版本|两版|沿用|继承|迁移|复用",text):
        return "inherit"
    matches = [name for name, words in _INTENTS if any(word in text for word in words)]
    if "inherit" in matches:
        return "inherit"
    whole = re.search(r"(?:整作|整款|全文|全游戏|游戏.{0,3}(?:汉化|翻译)|(?:汉化|翻译).{0,4}游戏)",text)
    checking = re.search(r"复查|检查|核对|核译|审校|翻译错|译错|不对|怎么叫|看看|是否正确|译名",text)
    if checking and not whole:
        if "review_catalog" in matches:
            return "review_catalog"
        if "rename" not in matches:
            return "inspect"
    if "rename" in matches and ("translate" not in matches or any(w in text for w in ("改名","改成","改为"))):
        return "rename"
    if "translate" in matches:
        return "translate"
    if "review_catalog" in matches:
        return "review_catalog"
    if "inspect" in matches and "translate" not in matches:
        return "inspect"
    return "needs_clarification"


def _handler(engine: str, intent: str, tools_root: Path) -> tuple[str | None, list[str], str, str]:
    if intent == "inspect":
        return None, [], "inspect_game", "先显示只读探查结果，由用户决定下一步。"
    if engine == "rpgmaker-mv-mz":
        if intent in {"rename", "inherit", "review_catalog","review_story"}:
            action = {"rename": "review_role_names", "inherit": "compare_old_version", "review_catalog": "review_catalog","review_story":"review_story"}[intent]
            return "rm_text_review.py", ["--review", "<中文副本>", "--work", "<工作目录>", "--engine", "local"], action, "需在正文复核窗口确认每一项。"
        return "one_click_rm.py", ["--local", "--progress-jsonl", "<原游戏目录>"], "translate_game", "会创建中文副本，用户确认后才可执行。"
    if engine == "unity":
        return None, [], "prepare_unity", "Unity 会在原目录安装运行时组件。本入口只给出探查结果，需从已验证的 Unity 流程单独确认。"
    if engine in {"godot", "renpy", "wolf-rpg", "electron", "tyrano-or-kirikiri"}:
        return "one_click_game_text.py", ["--inspect-only", "<游戏目录>"], "inspect_supported_engine", "先只读检查适配器报告。写回须从对应引擎流程明确确认。"
    return None, [], "inspect_unknown_engine", "未知引擎只提供探查报告，不能生成执行计划。"


def _roots(tools_root: str | Path | None) -> tuple[Path, Path]:
    """An explicit tools directory selects the original self-contained layout."""
    tools = Path(tools_root or Path(__file__).parent).resolve()
    if tools_root is not None:
        return tools, tools.parent
    import local_qwen
    return tools, local_qwen.selected_pack_root() or tools.parent


def plan(request: str, game_root: str | Path, *, tools_root: str | Path | None = None) -> dict[str, Any]:
    """Produce a confirmation-required plan.  No game files are changed."""
    probe = game_probe.probe(game_root)
    intent = classify(request)
    root, pack = _roots(tools_root)
    handler, args, action, boundary = _handler(probe["engine"], intent, root)
    text = request.strip()
    catalog = wants_catalog(text)
    nearby = discover_review_paths(game_root, tools_root=tools_root)
    previous = []
    comparing=intent=="inherit" and compare_story_request(text)
    if probe["engine"] in ("unity","renpy") and (comparing or intent=="review_story" or intent=="translate" and _story_check(text)):
        from story_external import candidate,ready
        engine,source=probe["engine"],Path(probe["root"])
        target=candidate(engine,source)
        nearby=[]
        if intent=="review_story" or comparing:
            action="compare_story_editions" if comparing else "review_story"
            if not ready(engine,source):
                handler,args=None,[]
                boundary=("未找到可审校的 Unity 简中词典，请先从 Unity 专用入口完成填字。" if engine=="unity"
                          else "未找到这部作品的简中副本和翻译结果。请选择原作，或先完成本机汉化。")
            else:
                handler,args="story_external.py",["--engine",engine,"--source","<游戏目录>"]
                if engine=="renpy":
                    args+=["--review",str(target)]
                nearby=[{"review":str(target)}]
                boundary=("选择旧版目录，只对比同一作品的人工改译，不调用模型。选中并确认后才写回。"
                          if comparing else "只查看剧情线索，不调用模型。" if story_mode(text)=="view" else
                          "只核对已有日译中结果，分批保存建议。")
                boundary+=("Unity 共享译文影响全部同文位置，仅手动确认后更新简中词典。不安装插件。"
                           if engine=="unity" else "只处理简中副本。共享译文需手动确认。")
                if not comparing and engine=="renpy" and story_mode(text)=="auto":
                    boundary+=" 仅对有首译记录、复验通过的明文台词自动写回，保留人工决定。"
        elif engine=="renpy":
            if target.exists() or source.name.casefold().endswith("-简中") or (source/"LocalAI-翻译结果.json").exists():
                handler,args,action=None,[],"review_story"
                boundary="已有简中副本或选中了汉化结果，未安排再次翻译。请选原作并要求审校剧情。"
            else:
                action="translate_game_then_review_story"
                args=["--local","--progress-jsonl","<原游戏目录>"]
                boundary="用本机模型生成独立简中副本，释放翻译模型后审校剧情。共享译文须手动确认。"
                if story_mode(text)=="auto":
                    boundary+=" 只自动修复复验通过的明文错译，可以撤回。"
                if not (root/"story_external.py").is_file():
                    handler,args=None,[]
                    boundary="当前工具包没有 Ren’Py 剧情审校入口。"
    if intent=="inherit" and probe["engine"]=="rpgmaker-mv-mz":
        from rm_version_prefill import discover
        previous = [str(p) for p in discover(Path(probe["root"]), pack / "work")]
        if not nearby and any(s in text for s in ("新增","翻译新","汉化新","更新部分")):
            if len(previous)==1:
                handler,args,_,_ = _handler(probe["engine"], "translate",root)
                action = "translate_then_inherit"
                boundary = "沿用所列旧版中可确定未变的译文，翻译其余内容。完成后请在正文复核中对比人工改译和角色。"
                if include_textures(text):
                    boundary+=" 同时沿用同路径、原图完全一致且已核实的旧版贴图决定，可单独撤回。"
                else:
                    boundary+=" 不自动迁移贴图决定。"
            else:
                handler,args = None,[]
                boundary = "未找到唯一可核验的旧版。可先单独汉化，再从正文复核的“对比旧版”手动选取。"
    if (intent=="review_story" or intent in ("translate","inherit") and _story_check(text)) and probe["engine"]=="rpgmaker-mv-mz" and handler:
        if intent=="translate":
            action="translate_game_then_review_story"
        boundary=(boundary+" 关闭旧版对比后进入剧情审校。" if intent=="inherit" else
                  "生成中文副本，释放 Sakura 后继续。" if intent=="translate" else "")
        boundary+=dict(view="只打开剧情和人物线索，不调用审校模型。",
                       review="用本机模型续审对白和选项，分批保存建议，不改副本。",
                       auto="用本机模型重新审校，只自动写回有明确依据且复验通过的错误，跳过人工决定。可撤回本批。")[story_mode(text)]
        if catalog:
            boundary+=" 关闭剧情审校后打开本作词表与核译。"
    elif intent == "translate" and catalog and probe["engine"] == "rpgmaker-mv-mz":
        action = "translate_game_then_review_catalog"
        boundary += " 完成后释放 Sakura，自动打开正文复核，用本机看图模型核译疑点。改译由你确认。"
    elif intent=="review_catalog" and handler=="rm_text_review.py":
        boundary = ("只打开本作词表，不调用模型。" if view_only(text) else
                    "打开本作词表后，本机模型会核对指定译名或优先疑点。请核对建议后自行采用。")
    if handler is not None and not (root / handler).is_file():
        handler, args = None, []
        boundary = "本机没有找到已验证的处理入口，不能执行。"
    if handler == "one_click_rm.py" and pack != root.parent:
        args.extend(["--output-root", str(pack)])
    status = "ready_for_confirmation" if handler else ("inspect_only" if intent == "inspect" else "needs_clarification")
    if intent == "needs_clarification":
        status,handler,args,action="needs_clarification",None,[],"inspect_unknown_engine"
        boundary = "请说明是整作汉化、只检查、审校剧情、复查装备技能、沿用旧版，还是改角色译名。"
    return {
        "previous":previous,
        "reuse_textures":action=="translate_then_inherit" and include_textures(text),
        "status": status,
        "request": request,
        "intent": intent,
        "action": action,
        "engine": probe["engine"],
        "handler": handler,
        "arguments": args,
        "requires_confirmation": handler is not None,
        "boundary": boundary,
        "probe": probe,
        "known_results": nearby,
        "output_hint": (nearby[0]["review"] if len(nearby)==1 else
                        str(target) if probe["engine"]=="renpy" and action=="translate_game_then_review_story" else str(pack)),
        "writes": [],
        "execution": "由宿主在用户确认后，以参数数组启动已验证入口。",
    }


def view_only(text: str) -> bool:
    return any(k in text for k in ("先别","不要核译","不调用模型","只看","只浏览","不跑模型","别用模型","不用模型"))


def sakura_environment(tools_root: str | Path, report=lambda _: None) -> dict[str, str]:
    """Check an already-running loopback Sakura server.  It never starts one."""
    root = str(Path(tools_root).resolve())
    inserted = root not in sys.path
    if inserted:
        sys.path.insert(0, root)
    try:
        local_qwen = importlib.import_module("local_qwen")
        ok, detail = local_qwen.probe()
        if not ok:
            raise RuntimeError(f"本机 Sakura 未就绪。{detail}")
        model = local_qwen.active_local_model()
        if not local_qwen.is_galtransl_model(model):
            raise RuntimeError(f"当前回环模型不是 Sakura/GalTransl：{model}")
        report(f"已确认本机 Sakura：{model}")
        return {"HANHUA_LOCAL_PORT": str(local_qwen.LOCAL_PORT), "HANHUA_LOCAL_MODEL": model}
    finally:
        if inserted:
            sys.path.remove(root)


def _materialize_args(plan: dict[str, Any], *, review_dir: str | Path | None, work_dir: str | Path | None) -> list[str]:
    source = Path(plan["probe"]["root"]).resolve()
    args: list[str] = []
    for item in plan["arguments"]:
        if item == "<原游戏目录>" or item == "<游戏目录>":
            args.append(str(source))
        elif item == "<中文副本>":
            if not review_dir:
                raise ValueError("请选择中文副本后再打开正文复核。")
            args.append(str(Path(review_dir).resolve()))
        elif item == "<工作目录>":
            if not work_dir:
                raise ValueError("请选择对应工作目录后再打开正文复核。")
            args.append(str(Path(work_dir).resolve()))
        else:
            args.append(item)
    return args


class Execution:
    """A background local action whose model lease lives until child exit."""
    def __init__(self) -> None:
        self.done = threading.Event()
        self.process: subprocess.Popen[str] | None = None
        self.returncode: int | None = None
        self.error: str | None = None


def _identity(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(os.path.expanduser(str(path)))))


def _read_source(path: Path) -> str | None:
    try:
        value = path.read_text(encoding="utf-8-sig", errors="replace").strip()
    except OSError:
        return None
    return value or None


def discover_review_paths(game_root: str | Path, *, tools_root: str | Path | None = None, limit: int = 24) -> list[dict[str, str]]:
    """Find complete output/work pairs following one_click_rm's PACK layout.

    No candidate is inferred from a folder name.  Its source record must match
    the selected game identity, and its work state must include both required
    records.  This does not call a game adapter or touch a game file.
    """
    source = Path(game_root).resolve()
    candidates: list[dict[str, str]] = []
    _, pack = _roots(tools_root)
    selected_identity = _identity(source)
    if source.parent == pack and (source / "来源.txt").is_file():
        outputs = [source]
        declared = _read_source(source/"来源.txt")
        if not declared or not Path(declared).is_absolute():
            return []
        selected_identity = _identity(declared)
    else:
        outputs = [item for item in pack.iterdir() if item.is_dir() and item.name not in {"tools", "work", "output", "__pycache__"}]
    for output in outputs:
        if len(candidates) >= limit:
            break
        if output.resolve()!=output.absolute():
            continue
        owner = _read_source(output / "来源.txt")
        if owner is None or not Path(owner).is_absolute() or _identity(owner) != selected_identity:
            continue
        work = pack / "work" / output.name
        if not work.exists():
            # Match the writer's legacy shortening and conflicting-owner checks.
            from one_click_rm import work_folder
            try:
                work = work_folder(output, Path(owner))
            except (OSError, ValueError):
                continue
        if work.resolve()!=work.absolute():
            continue
        if not ((work / "source.txt").is_file() and (work / "locations.json").is_file() and (work / "ManualTransFile.json").is_file()):
            continue
        record = _read_source(work / "source.txt")
        if not record or not Path(record).is_absolute() or _identity(record) != selected_identity:
            continue
        candidates.append({"work": str(work), "review": str(output), "source": str(source)})
    return candidates


def execute(plan_data: dict[str, Any], *, tools_root: str | Path | None = None,
            review_dir: str | Path | None = None, work_dir: str | Path | None = None,
            report=lambda _: None, sakura_session=None) -> Execution:
    """Start only a pre-approved local handler after its loopback model check.

    `sakura_session`, when supplied by the host, must be a context manager that
    yields a complete environment mapping.  It owns server lifecycle.
    """
    if plan_data.get("status") != "ready_for_confirmation" or not plan_data.get("handler"):
        raise ValueError("这份计划不允许执行。请先查看探查结果或补充请求。")
    root = Path(tools_root or Path(__file__).parent).resolve()
    fresh = plan(str(plan_data.get("request") or ""), plan_data["probe"]["root"], tools_root=tools_root)
    if any(fresh.get(key) != plan_data.get(key) for key in ("status","action","engine","handler","arguments","previous","known_results","reuse_textures","boundary")):
        raise ValueError("计划已过期或被改动，请重新分析后确认。")
    plan_data = fresh

    def script_path(name: str) -> Path:
        script = (root / name).resolve()
        if script.parent != root or not script.is_file():
            raise ValueError("处理入口不在受信任的工具目录。")
        # Only the verified bridge can name a standalone launcher. This also
        # keeps the review batch published by one_click_rm usable after rollback.
        if tools_root is None and name in {"one_click_rm.py", "rm_text_review.py"}:
            return getattr(__loader__, "local_ai_launchers", {}).get(name, script)
        return script

    handler = script_path(str(plan_data["handler"]))
    source = Path(plan_data["probe"]["root"]).resolve()
    if not source.is_dir():
        raise ValueError("选择的游戏目录已不存在。")
    needs_sakura = handler.name == "one_click_rm.py" or (handler.name=="one_click_game_text.py" and "--local" in plan_data["arguments"])
    if needs_sakura and (source.name.casefold().endswith(("-cn", "-zh", "-简中")) or (source/"来源.txt").is_file()):
        raise ValueError("请选择原游戏目录。中文副本只能用于正文复核。")
    if handler.name=="rm_text_review.py" and not any(
            review_dir and work_dir and _identity(review_dir)==_identity(p["review"])
            and _identity(work_dir)==_identity(p["work"]) for p in fresh["known_results"]):
        raise ValueError("未找到与所选游戏和任务对应的中文副本，请先汉化或核对目录。")
    args = _materialize_args(plan_data, review_dir=review_dir, work_dir=work_dir)
    if needs_sakura and sakura_session is None:
        inserted = str(root) not in sys.path
        if inserted:
            sys.path.insert(0, str(root))
        try:
            local_session = importlib.import_module("game_local_session")
            sakura_session = local_session.sakura
        except ModuleNotFoundError:
            # Older tool bundles can still run after a direct, verified local probe.
            sakura_session = None
        finally:
            if inserted:
                sys.path.remove(str(root))
    execution = Execution()
    active_key = _identity(source)
    with _ACTIVE_LOCK:
        if active_key in _ACTIVE:
            raise RuntimeError("该游戏的相同动作正在运行。请等待完成后再试。")
        _ACTIVE.add(active_key)
    def worker() -> None:
        try:
            produced = ""
            session = (sakura_session(report=report) if needs_sakura and sakura_session else contextlib.nullcontext(
                sakura_environment(root, report) if needs_sakura else {}))
            with session as extra:
                env = os.environ.copy()
                env.update({str(key): str(value) for key, value in dict(extra).items()})
                if needs_sakura:
                    env["HANHUA_LOCAL_MODEL"] = env.get("HANHUA_LOCAL_MODEL") or "sakura-galtransl-7b-v3-7"
                env["HANHUA_GAME_REQUEST"] = str(plan_data.get("request") or "")
                env["PYTHONUTF8"]="1"
                env["HANHUA_REVIEW_PREPARE"]="0"
                env.pop("HANHUA_PREVIOUS_WORK",None)
                env.pop("HANHUA_INHERIT_TEXTURES",None)
                if plan_data["intent"]=="inherit" and len(plan_data["previous"])==1:
                    env["HANHUA_PREVIOUS_WORK"]=plan_data["previous"][0]
                    if plan_data["reuse_textures"]:
                        env["HANHUA_INHERIT_TEXTURES"]="1"
                env.pop("HANHUA_CLOUD_CONFIG", None)
                env.pop("HANHUA_API_SCOPE", None)
                env.pop("HANHUA_API_BATCH", None)
                env["NO_PROXY"] = "127.0.0.1,localhost"
                env["no_proxy"] = env["NO_PROXY"]
                command = [sys.executable, "-B", "-X", "utf8", str(handler), *args]
                report("已启动 " + ACTIONS.get(plan_data["action"],"本机检查"))
                execution.process = subprocess.Popen(command, cwd=str(root), env=env, text=True,
                                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf8",errors="replace",
                                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if execution.process.stdout:
                    for line in execution.process.stdout:
                        msg = line.strip()
                        if msg.startswith("{"):
                            try:
                                evt = json.loads(msg)
                                if isinstance(evt,dict):
                                    produced = evt.get("output") or produced
                                    msg = evt.get("message") or ""
                            except ValueError:
                                pass
                        if msg and not (msg.startswith(("translate ","progress ","翻译走填字口 ","===="))):
                            report(msg)
                    execution.process.stdout.close()
                execution.returncode = execution.process.wait()
                if produced:
                    report("结果目录  "+str(produced))
            if execution.returncode == 0 and plan_data["action"] in ("translate_game_then_review_catalog","translate_then_inherit","translate_game_then_review_story"):
                renpy=plan_data["engine"]=="renpy"
                if renpy:
                    from story_external import candidate, ready
                    dest=candidate("renpy",source)
                    results=[{"review":str(dest)}] if produced and ready("renpy",source) else []
                else:
                    results = discover_review_paths(source, tools_root=tools_root)
                if produced:
                    results=[p for p in results if _identity(produced)==_identity(p["review"])]
                if len(results)==1:
                    pair = results[0]
                    review_command = [sys.executable, "-B", "-X", "utf8"]
                    if renpy:
                        review_command.extend([str(root/"story_external.py"),"--engine","renpy","--source",str(source),
                                               "--review",pair["review"]])
                    else:
                        review_command.extend([str(script_path("rm_text_review.py")),"--review", pair["review"],
                                               "--work", pair["work"], "--engine", "local"])
                    step={"translate_game_then_review_story":"剧情审校","translate_then_inherit":"旧版对照"}.get(plan_data["action"],"装备和技能复核")
                    report("翻译完成，正在打开"+step+"  "+pair["review"])
                    review_env=dict(env)
                    for k in ("HANHUA_LOCAL_PORT","HANHUA_LOCAL_MODEL"):
                        review_env.pop(k,None)
                    review = subprocess.Popen(review_command, cwd=str(root), env=review_env, text=True,
                                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf8",errors="replace",
                                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    if review.stdout:
                        for line in review.stdout:
                            report(line.rstrip())
                        review.stdout.close()
                    execution.returncode=review.wait()
                else:
                    raise RuntimeError("已完成翻译，无法唯一确定复核副本。请在汉化记录中打开正文复核。")
        except Exception as exc:  # noqa: BLE001
            execution.error = str(exc)
            report("无法启动：" + execution.error)
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE.discard(active_key)
            execution.done.set()
    threading.Thread(target=worker, daemon=True).start()
    return execution


ACTIONS = {
    "translate_game": "生成中文副本",
    "translate_game_then_review_catalog": "生成中文副本，再用本机模型核对疑点",
    "translate_game_then_review_story": "生成中文副本，再审校剧情",
    "review_story": "剧情审校与人物线索",
    "compare_story_editions": "对比旧版人工改译",
    "translate_then_inherit": "复用未变译文，再翻译新增内容",
    "inspect_game": "只读检查",
    "review_role_names": "打开角色记忆",
    "review_catalog": "核对本作译名",
    "compare_old_version": "对比旧版",
    "prepare_unity": "查看 Unity 准备条件",
    "inspect_supported_engine": "只读检查游戏资源",
    "inspect_unknown_engine": "查看识别线索",
}


def describe(value):
    probe = value["probe"]
    label = {"rpgmaker-mv-mz":"RPG Maker MV / MZ", "unknown":"引擎待确认",
             "rpgmaker-legacy":"旧版 RPG Maker"}.get(value["engine"],value["engine"])
    lines = [label+"    ·    "+ACTIONS[value["action"]],value["boundary"]]
    if value["handler"] in ("one_click_rm.py","story_external.py") or value["action"]=="translate_game_then_review_story":
        lines.append(("游戏位置  " if value["engine"]=="unity" else "副本位置  ")+value["output_hint"])
    if value["handler"]=="rm_text_review.py" and len(value["known_results"])!=1:
        lines.append("请先完成汉化，或直接选中要复核的中文副本目录。")
    if len(value["previous"])==1:
        lines.append("匹配到的旧版  "+value["previous"][0])
    elif value["previous"]:
        lines.append("匹配到多个旧版，请在正文复核中手动选择。")
    lines.extend(["","识别依据  "+"、".join(probe["evidence"] or ["未发现完整的引擎标记"]),
                  f"已查看 {probe['files_seen']} 个文件名"+("（已达抽样上限）" if probe['scan_limited'] else "")])
    if probe["samples"]:
        lines.append("\n可见文字抽样")
        lines.extend(s["file"]+"  "+s["location"]+"    "+" ".join(s["text"].split())[:86]
                     for s in probe["samples"][:5])
    return "\n".join(lines)


def run_gui(tools_root: str | Path | None = None) -> None:
    import tkinter as tk
    from tkinter import filedialog, ttk, scrolledtext
    from memory_window import configure_style
    from rm_ui_appearance import read_theme
    window = tk.Tk()
    window.title("游戏汉化助手  ·  Local AI")
    c = read_theme()
    configure_style(window,c)
    window.geometry("850x585")
    window.minsize(650,450)
    frame=ttk.Frame(window,padding=(22,17))
    frame.pack(fill="both",expand=True)
    frame.columnconfigure(1,weight=1)
    frame.rowconfigure(5,weight=1)
    ttk.Label(frame,text="游戏汉化助手",font=("Microsoft YaHei UI",16,"bold")).grid(
        row=0,column=0,columnspan=3,sticky="w")
    ttk.Label(frame,text="先识别游戏和处理范围。查看分析结果后，决定是否启动本机任务。",
              foreground=c["muted"]).grid(row=1,column=0,columnspan=3,sticky="w",pady=(3,15))
    selected = tk.StringVar()
    request = tk.StringVar(value="把这个游戏汉化，并检查装备和技能")
    current={}
    status=tk.StringVar(value="请选择游戏目录。")
    running=False
    events=queue.SimpleQueue()
    fields=[]
    for index,(caption,var) in enumerate([("游戏目录",selected),("希望怎么处理",request)],2):
        ttk.Label(frame,text=caption).grid(row=index,column=0,sticky="w",padx=(0,12))
        entry=ttk.Entry(frame,textvariable=var)
        entry.grid(row=index,column=1,columnspan=1 if index==2 else 2,sticky="ew",pady=4)
        fields.append(entry)
    browse=ttk.Button(frame,text="选择目录",command=lambda:selected.set(
        filedialog.askdirectory(parent=window,mustexist=True,title="选择游戏目录") or selected.get()))
    browse.grid(row=2,column=2,padx=(8,0))
    fields.append(browse)
    ttk.Label(frame,text="例如「只检查」「审校剧情」「沿用旧版，翻译新增剧情」",
              foreground=c["muted"]).grid(row=4,column=1,columnspan=2,sticky="w",pady=(1,10))
    output=scrolledtext.ScrolledText(frame,width=40,height=8,wrap="word",font=("Microsoft YaHei UI",10),
             background=c["surface"],foreground=c["ink"],relief="flat",padx=14,pady=12,state="disabled")
    output.grid(row=5,column=0,columnspan=3,sticky="nsew")
    bar=ttk.Frame(frame)
    bar.grid(row=6,column=0,columnspan=3,sticky="ew",pady=(14,0))
    ttk.Label(bar,textvariable=status,width=1).pack(side="left",fill="x",expand=True)
    def write(message,reset=False):
        output.configure(state="normal")
        if reset:
            output.delete("1.0","end")
        output.insert("end",message+"\n")
        output.see("1.0" if reset else "end")
        output.configure(state="disabled")
    def invalidate(*_):
        current.clear()
        go.state(["disabled"])
        status.set("请先分析当前请求。")
        write("分析时只读取游戏文件，不会运行游戏或写入原件。",True)
    def busy(value):
        nonlocal running
        running=value
        for control in fields+[analyze]:
            control.state(["disabled" if value else "!disabled"])
        go.state(["disabled"])
    def poll():
        for _ in range(80):
            try:
                kind,obj=events.get_nowait()
            except queue.Empty:
                break
            if kind=="line":
                write(obj)
                status.set(obj[:40])
                continue
            busy(False)
            if kind=="plan":
                current.update(obj)
                write(describe(obj),True)
                ready=obj["status"]=="ready_for_confirmation"
                if obj["handler"]=="rm_text_review.py" and len(obj["known_results"])!=1:
                    ready=False
                if ready:
                    go.state(["!disabled"])
                status.set("请核对上方处理范围。" if ready else "已完成只读分析。")
            else:
                current.clear()
                status.set(obj)
                write(obj)
            return
        window.after(80,poll)
    def launch(inspect):
        folder=selected.get().strip().strip('"')
        text=request.get().strip()
        if not folder or not text:
            status.set("请填写游戏目录和请求。")
            return
        if running or not inspect and not current:
            return
        busy(True)
        status.set("正在识别游戏…" if inspect else "正在启动本机任务…")
        write(status.get(),True)
        def worker():
            try:
                if inspect:
                    events.put(("plan",plan(text,folder,tools_root=tools_root)))
                    return
                pairs=current["known_results"]
                pair=pairs[0] if len(pairs)==1 else {}
                job=execute(current,tools_root=tools_root,review_dir=pair.get("review"),work_dir=pair.get("work"),
                            report=lambda line:events.put(("line",line)))
                job.done.wait()
                events.put(("done",job.error or ("处理结束。" if job.returncode==0 else "任务未完成，请查看上方记录。")))
            except Exception as exc:
                events.put(("error",str(exc)))
        threading.Thread(target=worker,daemon=True).start()
        window.after(60,poll)
    go=ttk.Button(bar,text="确认并开始",style="Save.TButton",command=lambda:launch(False),state="disabled")
    go.pack(side="right")
    analyze=ttk.Button(bar,text="分析请求",command=lambda:launch(True))
    analyze.pack(side="right",padx=9)
    for var in (selected,request):
        var.trace_add("write",invalidate)
    window.protocol("WM_DELETE_WINDOW",lambda:status.set("请等处理结束或关闭正文复核窗口后再退出。") if running else window.destroy())
    window.mainloop()

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成游戏汉化助手的只读执行计划")
    parser.add_argument("game_root", nargs="?")
    parser.add_argument("request", nargs="?")
    parser.add_argument("--tools-root")
    parser.add_argument("--gui", action="store_true")
    args = parser.parse_args(argv)
    if args.gui:
        run_gui(args.tools_root)
        return 0
    if not args.game_root or not args.request:
        parser.error("请提供游戏目录和自然语言请求，或使用 --gui")
    print(json.dumps(plan(args.request, args.game_root, tools_root=args.tools_root), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
