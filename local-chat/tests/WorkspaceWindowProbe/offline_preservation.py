"""Exercise saved quotes, local presets, reuse and draft transfers without inference."""
import argparse
import hashlib
import time
import traceback
import uuid
from pathlib import Path

import run
from chat_reference import choose, read, select
from footer_actions import MEDIA_FIXTURE, selected_id, wait_until
from video_versions import prepare, selected
from window_layout import normal_close

CHAT = "沿用《临江码头》的原文，借用《远山手记》的写法。"
OTHER = "只属于另一份会话的草稿。"
SOURCE = "渡口旁停着两艘船。"
BEFORE = "风吹过芦苇。"
AFTER = "桥边的芦苇随风低垂。"
ORIGINAL = "未发稿，灯塔在左边。"
TAKE = "让 <Picture 1> 和 <Picture 2> 依次入画。"
PRESET = "小窗横版"
STUDIO_ORIGINAL = "A white sail moves toward the bridge."
TRANSLATION = "一面白帆向桥驶去。"
SELECTION = "做个五秒的短片，纸船从桥下缓慢漂过。"
VIDEO_PARTS = {"reuse", "presets", "transfer"}
CHAT_TRANSFERS = ("chat-target", "chat-studio")
HISTORY_CASES = ("history-read", "history-identity", "history-glossary", "history-transfer")
PARTS = ("quotes", "presets", "reuse", "profiles", "transfer", "selection", "draft-exit", "legacy-history",
         *CHAT_TRANSFERS, *HISTORY_CASES)
# This three-launch check has its own receipt. Keep the release suite's default sequence intact.
JOB_READ = "history-job-read"


def configure_profiles(root):
    path = root / "runtime/video-model-profiles.json"
    catalog = run.get(path)
    first, = catalog["profiles"]
    assert first["Id"] == "minimax-h3"
    catalog["profiles"].append(dict(first, Id="alternate", DisplayName="验收副本"))
    run.put(path, catalog)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def configure(root, *, selection=False):
    configure_profiles(root)
    data = root / "local-chat/data"
    (data / "ui-language.txt").write_text("zh-CN", encoding="utf-8")
    settings = run.get(data / "settings.json")
    assert settings["startup_model"] == "none" and not settings["use_memos"] and not settings["save_chat_logs"]
    assert b"soun" not in MEDIA_FIXTURE.read_bytes()
    prepare(root)
    video_file = data / "video-sessions.json"
    videos = run.get(video_file)
    history = next(item for item in videos["sessions"] if item["id"] == "video-history")
    history.update(draftPrompt=ORIGINAL, lastError=None, lastStatus=None, automaticDuration=False,
                   qualityMode="manual", automaticMedia=False)
    images = []
    for i, name in enumerate(("BrandApricot.png", "BrandCoast.png"), 1):
        path = root / f"ref-{i}" / "same.png"
        path.parent.mkdir()
        path.write_bytes((run.HERE.parents[1] / "src/QwenLocalChat.WinUI/Assets" / name).read_bytes())
        images.append(str(path))
    tags = {f"<Picture {i}>": file for i, file in enumerate(images, 1)}
    req = history["versions"][0]["request"]
    req.update(prompt=TAKE, media=dict(mode=3, referenceImagePath=images[0], referenceImagePaths=images))
    req["origin"].update(editor=dict(text=TAKE, tagSources=tags),
                         mediaHashes={p: digest(Path(p).read_bytes()) for p in images})
    if selection:
        history.update(conditioningMode="text", referenceImagePath=images[0], referenceImagePaths=images,
                       width=640, height=384, durationSeconds=8, steps=14, seed=149, randomSeed=False)
        peer = next(item for item in videos["sessions"] if item["id"] == "video-same-title")
        peer.update(draftPrompt="旁稿独有，旧码头不动。", automaticDuration=False, qualityMode="manual",
                    automaticMedia=False, seed=791, randomSeed=False)
    run.put(video_file, videos)
    run.put(data / "video-generation-presets.json",
            [dict(Id="mine", Name=PRESET, ProfileId="minimax-h3",
                  Overrides=dict(Width=640, Height=384, Seed=149, RandomSeed=False, DurationSeconds=8, Steps=14,
                                 AutomaticDuration=False)),
             dict(Id="framing", Name="  Frame  ", ProfileId="minimax-h3", Overrides=dict(Width=640, Height=384)),
             dict(Id="mine", Name=PRESET, ProfileId="alternate", Overrides=dict(Seed=789))])

    def source(key, title, line):
        return dict(id=key, title=title, isDefaultTitle=False,
                    transcript=[dict(label="你", text=line, turnId=key), dict(label="AI", text="收到。", turnId=key)],
                    history=[dict(role="user", content=line, turnId=key),
                             dict(role="assistant", content="收到。", turnId=key)])

    def quote(chat, excerpt, purpose, query):
        return dict(sessionId=chat["id"], title=chat["title"], row=0, turnId=chat["id"], speaker="你",
                    excerpt=excerpt, digest=digest(excerpt.encode()).upper(), purpose=purpose, matchedQuery=query)

    card = source("card", "临江码头", SOURCE)
    style = source("style", "远山手记全稿", AFTER + "这里不是选段。")
    picks = quote(card, SOURCE, "raw", "临江码头")
    picks["additional"] = [quote(style, BEFORE, "style", "远山手记")]
    a, b = source("A", "同一标题", "第一份稿"), source("B", "同一标题", "第二份稿")
    if selection:
        a["transcript"][1]["text"] = a["history"][1]["content"] = "前文不要。" + SELECTION + "后文不要。"
    a.update(draftInput=CHAT, draftReference=picks)
    b.update(draftInput=OTHER)
    run.put(data / "sessions.json", dict(version=1, activeId="A", sessions=[a, b, card, style]))


def chat_values(client):
    doc = run.get(client.dir / "local-chat/data/sessions.json")
    return {item["id"]: item for item in doc["sessions"]}


def edit_quotes(c, record):
    assert read(c, "MessageInput") == CHAT
    first = chat_values(c)["A"]["draftReference"]
    c.click("ReviewChatReferencePart_0_1")
    assert read(c, "ChatReferenceText", BEFORE) == BEFORE
    choose(c, "cancel")
    assert chat_values(c)["A"]["draftReference"] == first
    c.click("ReviewChatReferencePart_0_1")
    read(c, "ChatReferenceChanged", "已变化")
    choose(c, "secondary")
    read(c, "ChatReferenceInfo", "多条")
    c.select("ChatReferenceMatches", "style:0")
    read(c, "ChatReferenceText", AFTER)
    select(c, AFTER)
    choose(c)
    wait_until(c, lambda: chat_values(c)["A"]["draftReference"]["additional"][0]["excerpt"] == AFTER)
    c.select("SessionPicker", "B")
    assert read(c, "MessageInput", OTHER) == OTHER
    c.select("SessionPicker", "A")
    assert read(c, "MessageInput", CHAT) == CHAT
    check_quotes(c, record, "reselected")


def check_quotes(c, record, step):
    chats = chat_values(c)
    first = chats["A"]["draftReference"]
    second, = first["additional"]
    assert first["sessionId"] == "card" and first["purpose"] == "raw" and first["excerpt"] == SOURCE
    assert second["sessionId"] == "style" and second["purpose"] == "style" and second["excerpt"] == AFTER
    assert second["digest"] == digest((AFTER + "这里不是选段。").encode()).upper()
    assert chats["A"]["draftInput"] == CHAT and chats["B"]["draftInput"] == OTHER
    assert not chats["B"].get("draftReference") and all(len(item["history"]) == 2 for item in chats.values())
    record(step + "-quotes", first.get("matchedQuery") == "临江码头"
           and second.get("matchedQuery") == "远山手记", first)


def intact_video(state):
    params = tuple(state.get(field) for field in ("width", "height", "seed", "randomSeed", "durationSeconds", "steps"))
    versions = state["versions"]
    return (state.get("selectedVersionId") == "a" and Path(state["lastOutputPath"]).parent.name == "a"
            and state["draftPrompt"] == ORIGINAL and not state.get("referenceImagePaths")
            and params == (640, 384, 149, False, 8, 14) and not state.get("automaticDuration")
            and {v["id"]: v["request"]["settings"]["seed"] for v in versions} == {"a": 37, "b": 81}
            and len(versions) == 2 and all(Path(v["outputPath"]).parent.name == v["id"]
            and digest(Path(v["outputPath"]).read_bytes()) == v["outputSha256"] for v in versions))


def edit_video(c, *, reopening=False):
    c.click("VideoModeItem")
    c.select("VideoSessionPicker", "video-history")
    wait_until(c, lambda: "VideoVersionPicker" in c.req("rects")["bounds"])
    if not reopening:
        assert selected_id(c, "VideoVersionPicker") == "b"
        c.select("VideoVersionPicker", "a")
        wait_until(c, lambda: selected(c).get("selectedVersionId") == "a")
    assert selected_id(c, "VideoVersionPicker") == "a"
    if "VideoEditDraft" in c.req("rects")["bounds"]:
        c.click("VideoEditDraft")
    wait_until(c, lambda: "VideoPromptInput" in c.req("rects")["bounds"])


def open_parameters(c):
    if "VideoJobWidthSetting" not in c.req("rects")["bounds"]:
        c.click("VideoJobParametersExpander")
    wait_until(c, lambda: "VideoJobWidthSetting" in c.req("rects")["bounds"])


def close_parameters(c):
    if "VideoJobWidthSetting" in c.req("rects")["bounds"]:
        c.click("CloseVideoJobParametersButton")
        wait_until(c, lambda: "VideoJobWidthSetting" not in c.req("rects")["bounds"])


def try_save(c, name):
    open_parameters(c)
    c.click("SaveVideoGenerationPresetButton")
    c.set_value("VideoGenerationPresetName", name)
    choose(c)


def presets(c, record):
    path = c.dir / "local-chat/data/video-generation-presets.json"
    peer = selected(c, "video-same-title")
    open_parameters(c)
    c.select("VideoGenerationPresetPicker", "mine")
    wait_until(c, lambda: selected(c).get("seed") == 149)
    p = selected(c)
    assert intact_video(p), p
    before = path.read_bytes()
    c.set_value("VideoJobDurationSetting", "7")
    c.set_value("VideoJobDurationSetting", "8")
    c.set_value("VideoJobWidthSetting", "480")
    wait_until(c, lambda: selected(c).get("width") == 480)
    c.select("VideoGenerationPresetPicker", "framing")
    wait_until(c, lambda: selected(c).get("width") == 640)
    applied = selected(c)
    record("partial-preset", intact_video(applied) and applied.get("automaticDuration") is False
           and c.req("value", "VideoJobDurationSetting")["value"] == "8"
           and not c.toggle_state("VideoJobRandomSeedSetting")["isOn"], applied)
    c.click("SaveVideoGenerationPresetButton")
    c.set_value("VideoGenerationPresetName", " frame ")
    actions = c.req("capture-overlay", "ContentDialog")["actions"]
    duplicate = not next(a for a in actions if a["id"] == "PrimaryButton")["enabled"]
    c.set_value("VideoGenerationPresetName", "未保存的新名字")
    choose(c, "cancel")
    assert path.read_bytes() == before and intact_video(selected(c))
    c.click("DeleteVideoGenerationPresetButton")
    choose(c, "cancel")
    record("trimmed-preset-cancel", duplicate and path.read_bytes() == before and intact_video(selected(c))
           and selected_id(c, "VideoGenerationPresetPicker") == "framing", actions)
    close_parameters(c)
    c.select("VideoSessionPicker", "video-same-title")
    assert read(c, "VideoPromptInput", peer["draftPrompt"]) == peer["draftPrompt"]
    c.select("VideoSessionPicker", "video-history")
    wait_until(c, lambda: "VideoVersionPicker" in c.req("rects")["bounds"])
    if "VideoEditDraft" in c.req("rects")["bounds"]:
        c.click("VideoEditDraft")
    other = selected(c, "video-same-title")
    record("switched-preset", intact_video(selected(c)) and read(c, "VideoPromptInput", ORIGINAL) == ORIGINAL
           and all(other.get(k) == peer.get(k) for k in ("draftPrompt", "seed", "width", "durationSeconds")), other)
    elsewhere = run.get(path) + [dict(Id="other", ProfileId="alternate", Name="重新读取后保存", Overrides=dict(Seed=918))]
    run.put(path, elsewhere)
    expected = path.read_bytes()
    try_save(c, "冲突的尝试")
    wait_until(c, lambda: path.read_bytes() != expected or "未能保存" in c.req("value", "VideoJobStatus")["value"])
    current = run.get(path)
    record("stale-write", path.read_bytes() == expected,
           dict(actual=current, expected=elsewhere, status=read(c, "VideoJobStatus") if current == elsewhere else ""))
    close_parameters(c)


def reuse(c, record):
    assert read(c, "VideoPromptInput") == ORIGINAL
    c.click("ReuseVideoVersionButton")
    wait_until(c, lambda: selected(c).get("draftSourceId") == "a" and c.info("ReuseVideoVersionButton")["enabled"])
    first = selected(c)
    assert read(c, "VideoPromptInput", TAKE) == TAKE
    assert (first["width"], first["height"], first["seed"], first["durationSeconds"], first["steps"]) == (256, 256, 37, 5, 10)
    assert first["previousDraft"]["editor"]["text"] == ORIGINAL
    assert [Path(p).parent.name for p in first["referenceImagePaths"]] == ["ref-1", "ref-2"]
    c.click("ReuseVideoVersionButton")
    wait_until(c, lambda: c.info("ReuseVideoVersionButton")["enabled"])
    second = selected(c)
    record("repeat-saved", second.get("previousDraft") == first["previousDraft"],
           dict(first=first, second=second))
    if "RestoreVideoDraftButton" not in c.req("rects")["bounds"]:
        c.click("ClipMenuButton")
    c.click("RestoreVideoDraftButton")
    read(c, "VideoJobStatus", "换回")
    restored = selected(c)
    record("restored", read(c, "VideoPromptInput") == ORIGINAL and intact_video(restored), restored)


def studio_state(history, book):
    # Normal capture refreshes timestamps and fills in defaults. Compare the
    # actual draft, version ownership and user choices in this fixture by ID.
    fields = ("id", "title", "draftPrompt", "versions", "selectedVersionId", "lastOutputPath",
              "previousDraft", "draftChatSource", "pendingFilm", "deferredFilms", "conditioningMode",
              "firstFramePath", "lastFramePath", "referenceImagePath", "referenceImagePaths",
              "referenceVideoPaths", "referenceAudioPaths", "width", "height", "seed", "randomSeed",
              "durationSeconds", "steps", "qualityMode", "automaticDuration")
    sessions = sorted(history["sessions"], key=lambda item: item["id"])
    return dict(active=history["activeId"], studio=book,
                drafts=[dict({k: item.get(k) for k in fields}, automaticMedia=bool(item.get("automaticMedia")))
                        for item in sessions])


def read_studio(c):
    data = c.dir / "local-chat/data"
    return studio_state(run.get(data / "video-sessions.json"), run.get(data / "creative-studio.json"))


def open_translation(c, draft_id=None, expected=TRANSLATION, *, observe=None):
    def click(key):
        wait_until(c, lambda: c.info(key)["enabled"])
        c.click(key)

    c.click("HanhuaModeItem")
    actions = wait_until(c, lambda: {"StudioAction", "StudioHomeMore"} & c.req("interactive-rects")["bounds"].keys())
    source = observe() if observe else None
    if "StudioAction" in actions:
        c.click("StudioAction")
    else:
        c.click("StudioHomeMore")
        click("StudioHomeWork")
    if draft_id is None:
        click("StudioNewTranslation")
        read(c, "StudioOriginal")
        c.set_value("StudioOriginal", STUDIO_ORIGINAL)
        choose(c)
        read(c, "StudioTranslation")
        c.set_value("StudioTranslation", TRANSLATION)
    else:
        click("StudioTranslations")
        click("StudioDraft" + draft_id)
    assert read(c, "StudioTranslation", expected) == expected
    return source


def studio_transfer(c, record, retry=None):
    open_translation(c, retry["studio"]["translations"][0]["id"] if retry is not None else None)
    choose(c)
    wait_until(c, lambda: c.info("StudioToVideo")["enabled"])
    c.click("StudioToVideo")
    read(c, "StudioSendHint", "只新建草稿")
    before = read_studio(c)
    draft, = before["studio"]["translations"]
    assert draft["original"]["text"] == STUDIO_ORIGINAL and draft["text"] == TRANSLATION
    assert before["active"] == "video-history" and not before["studio"]["trips"]
    if retry is None:
        # On Windows an ordinary read handle denies the store's atomic file replacement.
        with (c.dir / "local-chat/data/video-sessions.json").open("rb"):
            confirmation = choose(c)
            assert confirmation["result"] == "Primary"
            wait_until(c, lambda: c.info("ArtStudioProblem"))
            problem = choose(c, "cancel")
            assert "未完成" in problem["title"]
        released = read_studio(c)
        record("blocked-transfer", released == before, dict(before=before, released=released, error=problem))
        return before

    # Retry the saved translation by ID after reopening, with the lock released.
    choose(c)
    prompt = read(c, "VideoPromptInput", TRANSLATION)
    state = read_studio(c)
    trip, = state["studio"]["trips"]
    created, = [s for s in state["drafts"] if s["id"] == state["active"]]
    previous = [s for s in state["drafts"] if s["id"] != state["active"]]
    record("retried-transfer", previous == before["drafts"] and trip["targetSession"] == created["id"]
           and trip["destination"] == "Video" and trip["source"]["session"] == draft["id"]
           and trip["source"]["text"] == TRANSLATION and not created.get("versions")
           and not created.get("referenceImagePaths") and not created.get("lastOutputPath")
           and prompt.splitlines() == created["draftPrompt"].splitlines() == [TRANSLATION, "目标语言  简体中文"], state)


def chat_transfer(c, record, start, close, blocked, origin):
    """Start on chat A in a running private fixture. Reopen that same library twice."""
    data = c.dir / "local-chat/data"
    chat, book = data / "sessions.json", data / "creative-studio.json"
    lock = {"target": chat, "studio": book}[blocked]
    before = chat_values(c)
    a, b = before["A"], before["B"]
    ref = a["draftReference"]
    assert a["title"] == b["title"] and (a["draftInput"], b["draftInput"]) == (CHAT, OTHER)
    assert ref["purpose"] == "raw" and ref["additional"][0]["purpose"] == "style"
    attachment, = a["draftAttachmentPaths"]
    original_file = digest(Path(attachment).read_bytes())
    assert read(c, "MessageInput", CHAT) == CHAT and selected_id(c, "SessionPicker") == "A"

    def translations(studio):
        return sorted((t["id"], t["original"]["session"], t["original"]["version"], t["original"]["text"],
                       t["language"], t["text"])
                      for t in studio["translations"])

    initial = run.get(book)
    source, = [t for t in initial["translations"] if t["id"] == origin]
    assert not initial["trips"] and source["text"] == TRANSLATION
    assert source["language"] == "简体中文" and source["original"]["session"] == origin
    assert len([t for t in initial["translations"] if t["original"]["text"] == STUDIO_ORIGINAL]) == 2

    def workspace():
        keys = c.req("interactive-rects")["bounds"]
        view = {k: selected_id(c, k) for k in ("SessionPicker", "HanhuaSessionPicker") if k in keys}
        view.update({k: c.req("value", k)["value"] for k in ("HanhuaSourcePath", "MessageInput") if k in keys})
        if "StudioHomeCard" in keys:
            # An empty translation workspace has no visible history bar.
            view["homeSession"] = selected_id(c, "HanhuaSessionPicker")
        return view

    source_view = open_translation(c, origin, observe=workspace)
    assert source_view.get("HanhuaSessionPicker") or source_view.get("homeSession"), source_view
    if blocked == "target":
        # This edit belongs to the source even when the new chat cannot be saved.
        source["text"] += "桅顶一只燕。"
        c.set_value("StudioTranslation", source["text"])
        assert read(c, "StudioTranslation", source["text"]) == source["text"]
    text = source["text"]
    context = "目标语言  简体中文"
    instruction = "请将原文翻译成简体中文。保留控制符，只输出本句译文。\n原文  " + STUDIO_ORIGINAL
    expected = "\n".join((text, context, instruction))

    def normalize(value):
        # WinUI uses CR in the editor. Preserve every line and all other characters.
        return value.replace("\r\n", "\n").replace("\r", "\n")

    with lock.open("rb"):
        c.click("StudioTranslateInChat")
        wait_until(c, lambda: c.info("ArtStudioProblem"))
        saved = run.get(chat)
        during = workspace()
        failure = dict(active=during.get("SessionPicker"), saved=saved["activeId"], source=source_view,
                       during=during, ids=sorted(s["id"] for s in saved["sessions"]), trips=run.get(book)["trips"])
    failure["notice"] = choose(c, "cancel")["title"]
    assert "未完成" in failure["notice"]
    mode = c.req("selected", "ModeSelector")["selectedElementId"]
    released = workspace()
    failure.update(mode=mode, released=released)
    source_ok = (mode == "HanhuaModeItem" and released == source_view or
                 mode == "ChatModeItem" and released.get("SessionPicker") == "A" and released.get("MessageInput") == CHAT)
    if "SessionPicker" in during:
        source_ok = source_ok and during["SessionPicker"] == "A"
    source_ok = source_ok and all(during[k] == source_view.get(k) for k in
                                  ("HanhuaSessionPicker", "HanhuaSourcePath", "homeSession") if k in during)
    c.click("ChatModeItem")

    def check(stage, live=True, target=None):
        check_idle(c)
        visible = read(c, "MessageInput") if live else None
        active = selected_id(c, "SessionPicker") if live else None
        doc, studio = run.get(chat), run.get(book)
        chats = {s["id"]: s for s in doc["sessions"]}
        ids = set(before) | ({target} if target else set())
        # First save fills empty lists and timestamps. Compare the user's data by ID.
        fields = ("title", "draftInput", "draftReference", "draftAttachmentPaths", "history", "transcript")
        intact = set(chats) == ids and len(doc["sessions"]) == len(ids) and all(
            (chats[key].get(k) or None) == (row.get(k) or None) for key, row in before.items() for k in fields)
        intact = intact and digest(Path(attachment).read_bytes()) == original_file
        trips = studio["trips"]
        ok = intact and translations(studio) == translations(initial) and not studio["returns"]
        ok = ok and doc["activeId"] == (target or "A") and (not live or active == doc["activeId"])
        if target:
            draft = chats.get(target, {})
            ok = ok and target not in before and len(trips) == 1 and trips[0]["destination"] == "Chat"
            ok = ok and trips[0]["targetSession"] == target and trips[0]["source"]["session"] == origin
            ok = ok and trips[0]["source"]["area"] == "Translation" and trips[0]["source"]["item"] == "translation"
            ok = ok and trips[0]["source"]["text"] == text and trips[0]["source"]["context"] == context
            ok = ok and trips[0]["language"] == source["language"] and normalize(trips[0]["instruction"]) == instruction
            ok = ok and normalize(draft.get("draftInput", "")) == expected
            ok = ok and not any(draft.get(k) for k in ("draftAttachmentPaths", "draftReference", "history", "transcript"))
            ok = ok and (not live or normalize(visible) == expected)
        else:
            ok = ok and source_ok and not trips and failure["saved"] == "A"
            ok = ok and failure["ids"] == sorted(before) and not failure["trips"]
            if live:
                ok = ok and visible == CHAT
        record(f"chat-{blocked}-{stage}", ok, dict(active=active, saved=doc["activeId"], ids=sorted(chats),
               originals=intact, translations=translations(studio), trips=trips, failure=failure, visible=visible))

    check("released")
    close()
    check("closed", live=False)
    start(again=True)
    check("reopened")
    open_translation(c, origin, text)
    c.click("StudioTranslateInChat")
    read(c, "MessageInput", text)
    target = selected_id(c, "SessionPicker")
    check("retried", target=target)
    close()
    start(again=True)
    check("retry-reopened", target=target)
    close()
    check("end", live=False, target=target)


def profile_guard(c, record):
    path = c.dir / "local-chat/data/video-generation-presets.json"
    saved = path.read_bytes()
    catalog = c.dir / "runtime/video-model-profiles.json"
    original = catalog.read_bytes()
    c.click("SettingsButton")
    c.click("VideoSettingsSectionItem")
    c.req("scroll-into-view", "RemoveVideoProfileButton", "center")
    wait_until(c, lambda: "RemoveVideoProfileButton" in c.req("rects")["bounds"])

    def remove(*, expect_confirmation=False):
        c.click("RemoveVideoProfileButton")
        def choices():
            return set(c.req("interactive-rects")["bounds"])
        # The remove confirmation is a Flyout. The underlying page can still show
        # the error from the preceding attempt, so check the popup first.
        if expect_confirmation:
            try:
                wait_until(c, lambda: "ConfirmProfileRemoval" in choices(), seconds=2)
            except AssertionError:
                if "VideoModelOperationStatus" not in choices():
                    raise
        else:
            wait_until(c, lambda: {"ConfirmProfileRemoval", "VideoModelOperationStatus"} & choices())
        if "ConfirmProfileRemoval" in choices():
            assert c.info("ConfirmProfileRemoval")["enabled"]
            c.click("CancelProfileRemoval")
            wait_until(c, lambda: "ConfirmProfileRemoval" not in choices())
            return "cancelled"
        return read(c, "VideoModelOperationStatus")

    try:
        linked = remove()
        record("linked-profile", "此档案有视频参数预设" in linked and path.read_bytes() == saved, linked)
        broken = b'[{"Id":"x","ProfileId":"minimax-h3","Name":"\xff","Overrides":{}}]'
        path.write_bytes(broken)
        invalid = remove()
        record("unreadable-profile", "无法读取视频参数预设" in invalid and path.read_bytes() == broken, invalid)
        path.write_bytes(b"[]")
        free = remove(expect_confirmation=True)
        record("free-profile", free == "cancelled" and catalog.read_bytes() == original, free)
        if free == "cancelled":
            # Removal initially edits only the private settings draft. Add a link
            # before Save to cover a change made after the first profile check.
            c.click("RemoveVideoProfileButton")
            wait_until(c, lambda: "ConfirmProfileRemoval" in c.req("interactive-rects")["bounds"])
            c.click("ConfirmProfileRemoval")
            read(c, "VideoModelOperationStatus", "已从草稿移除")
            assert catalog.read_bytes() == original
            path.write_bytes(saved)
            c.click("HeaderSaveSettingsButton")
            wait_until(c, lambda: "SettingsValidationInfo" in c.req("rects")["bounds"])
            linked_now = c.req("contains", "此档案有视频参数预设")["contains"]
            record("linked-before-save", linked_now and catalog.read_bytes() == original and path.read_bytes() == saved,
                   dict(presetsUnchanged=path.read_bytes() == saved, profilesUnchanged=catalog.read_bytes() == original,
                        validation=linked_now))
    finally:
        path.write_bytes(saved)
    c.click("CloseSettingsButton")
    if free == "cancelled":
        wait_until(c, lambda: "DiscardSettingsButton" in c.req("rects")["bounds"] and c.info("DiscardSettingsButton")["enabled"])
        c.click("DiscardSettingsButton")
    wait_until(c, lambda: "CloseSettingsButton" not in c.req("rects")["bounds"])


def after_restart(c, record, parts):
    if "quotes" in parts:
        c.click("ChatModeItem")
        c.select("SessionPicker", "A")
        assert read(c, "MessageInput", CHAT) == CHAT
        check_quotes(c, record, "reopened")
    if VIDEO_PARTS.intersection(parts):
        edit_video(c, reopening=True)
        state = selected(c)
        record("reopened-video", read(c, "VideoPromptInput") == ORIGINAL and intact_video(state), state)
    if "presets" in parts:
        path = c.dir / "local-chat/data/video-generation-presets.json"
        original = run.get(path)
        try_save(c, "重新读取后保存")
        wait_until(c, lambda: len(run.get(path)) == len(original) + 1)
        items = run.get(path)
        assert items[-1]["Name"] == "重新读取后保存"
        saved = items[-1]["Overrides"]
        record("fresh-write", [p["Overrides"]["Seed"] for p in items if p["ProfileId"] == "alternate"] == [789,918]
               and items[-1]["ProfileId"] == "minimax-h3" and saved["Seed"] == 149 and saved["RandomSeed"] is False
               and saved["DurationSeconds"] == 8 and saved.get("AutomaticDuration") is False
               and saved.get("AutomaticMedia") is False, items)
        close_parameters(c)
    if "profiles" in parts:
        profile_guard(c, record)


def matches_selection(draft, trip):
    source = trip["source"]
    pointer = draft.get("draftChatSource") or {}
    return (trip["destination"] == "Video" and source["area"] == "Chat" and source["session"] == "A"
            and source["text"] == SELECTION and source["passage"] == pointer
            and pointer.get("sessionId") == pointer.get("turnId") == "A" and pointer.get("row") == 1
            and pointer.get("excerpt") == draft["draftPrompt"] == SELECTION
            and not any(draft.get(k) for k in ("firstFramePath", "lastFramePath", "images", "referenceImagePath",
                                                "referenceImagePaths", "referenceVideoPaths", "referenceAudioPaths",
                                                "versions", "selectedVersionId", "lastOutputPath", "draftSourceId",
                                                "previousDraft")))


def check_selection_transfer(before, video, trips, text=None):
    if text is None:
        assert not trips, ("Return link created for a failed handoff", trips)
        assert video == before, "Blocked save changed the original video history"
        return
    trip, = trips
    draft, = [s for s in video["sessions"] if s["id"] == video["activeId"]]
    assert all(s["id"] != draft["id"] for s in before["sessions"])
    assert trip["targetSession"] == draft["id"] and text == SELECTION and matches_selection(draft, trip)
    assert draft["durationSeconds"] == 8 and draft["automaticDuration"] is False
    fields = ("id", "title", "draftPrompt", "selectedVersionId", "versions", "referenceImagePaths",
              "durationSeconds", "automaticDuration", "seed", "randomSeed", "width", "height", "steps")
    def originals(doc):
        return sorted(([s.get(k) for k in fields] for s in doc["sessions"] if s["id"] != draft["id"]),
                      key=lambda row: row[0])
    assert originals(video) == originals(before)
    return draft["id"]


def send_selection(c):
    assert read(c, "MessageInput", CHAT) == CHAT
    assert c.req("select-rich-range", "", SELECTION)["selected"] == SELECTION
    wait_until(c, lambda: "SendSelectedTextToVideo" in c.req("interactive-rects")["bounds"])
    c.click("SendSelectedTextToVideo")


def selection_transfer(c, record, start):
    from product_transfer import wait_for_source

    start(c, False, lambda root: configure(root, selection=True))
    edit_video(c)
    c.click("ChatModeItem")
    doc = c.dir / "local-chat/data/video-sessions.json"
    studio = doc.with_name("creative-studio.json")
    before = run.get(doc)
    assert before["activeId"] == "video-history" and selected(c)["selectedVersionId"] == "a"
    reference = chat_values(c)["A"]["draftReference"]
    assert reference["purpose"] == "raw" and reference["additional"][0]["purpose"] == "style"

    def check(step, text=None, notice=None):
        trips = run.get(studio)["trips"] if studio.exists() else []
        video = run.get(doc)
        target = check_selection_transfer(before, video, trips, text)
        chats = chat_values(c)
        assert chats["A"]["draftReference"] == reference and chats["A"]["draftInput"] == CHAT
        assert chats["B"]["draftInput"] == OTHER and not chats["B"].get("draftReference")
        record(step, True, dict(active=video["activeId"], ids=[s["id"] for s in video["sessions"]],
                                trips=trips, reference=reference, notice=notice, rows=history_drafts(video)))
        return target

    with doc.open("rb"):
        send_selection(c)
        mode = c.req("selected", "ModeSelector")["selectedElementId"]
        if mode != "ChatModeItem":
            record("blocked-selection", False, dict(mode=mode, saved=run.get(doc),
                                                    trips=run.get(studio)["trips"] if studio.exists() else []))
            normal_close(c)
            return
        notice = read(c, "ChatWorkspaceStatus", "无法创建视频草稿")
        assert read(c, "MessageInput") == CHAT
        check("blocked-selection", notice=notice)
        normal_close(c)
    check("closed-selection")
    check_idle(c)
    start(c, True)
    check("reopened-selection")
    send_selection(c)
    target = check("retried-selection", SELECTION)
    wait_for_source(c, "保留手动", target)
    c.click("OpenVideoChatSource")
    assert selected_id(c, "SessionPicker") == "A" and read(c, "MessageInput", CHAT) == CHAT
    normal_close(c)
    returned = check("returned-selection", SELECTION)
    assert returned == target
    check_idle(c)
    start(c, True)
    c.click("VideoModeItem")
    wait_for_source(c, "保留手动", target)
    assert check("retry-reopened-selection", SELECTION) == target
    normal_close(c)
    check_idle(c)


def check_idle(c):
    assert not (c.dir / "local-chat/data/video-job-runtime.json").exists()
    assert not (c.dir / "chat-request-body.json").exists()


def prepare_exit(root, *, keep_versions=False):
    configure(root, selection=True)
    data = root / "local-chat/data"
    video = run.get(data / "video-sessions.json")
    video["activeId"] = "video-history"
    if not keep_versions:
        for task in video["sessions"]:
            task.update(versions=[], lastOutputPath=None, selectedVersionId=None)
    run.put(data / "video-sessions.json", video)
    tasks = run.get(data / "hanhua-sessions.json")
    tasks["active_id"] = "hanhua-history"
    tasks["sessions"] = [s for s in tasks["sessions"] if s["id"] in ("hanhua-history", "hanhua-same-title")]
    for i, task in enumerate(tasks["sessions"], 1):
        task.update(kind="image", sourcePath=str(root / f"ref-{i}/same.png"), jobId=None,
                    glossary="王 = 国王" if task["id"] == "hanhua-history" else "剣 = 圣剑")
    run.put(data / "hanhua-sessions.json", tasks)


def history_drafts(video):
    # An untouched empty list may be omitted on disk. Keep the actual values,
    # including false/zero, order of like-named media and the earlier editor.
    fields = ("title", "draftPrompt", "selectedVersionId", "referenceImagePath", "previousDraft",
              "draftSourceId", "width", "height", "steps", "seed", "randomSeed", "durationSeconds",
              "automaticDuration", "draftChatSource", "firstFramePath", "lastFramePath", "lastOutputPath")
    rows = {s["id"]: dict({k: s.get(k) for k in fields}, images=s.get("referenceImagePaths") or [],
                          referenceVideoPaths=s.get("referenceVideoPaths") or [],
                          referenceAudioPaths=s.get("referenceAudioPaths") or [],
                          versions=s.get("versions") or []) for s in video["sessions"]}
    assert len(rows) == len(video["sessions"])
    return rows


def identity_assets(doc, root, glossary):
    """Check content as well as ownership. The two takes have the same filename."""
    def file(path):
        source = Path(path).resolve()
        name = source.relative_to(root.resolve()).as_posix()
        return dict(path=name, sha=digest(source.read_bytes()))

    rows = {s.get("Id", s.get("id")): s for s in doc["sessions"]}
    assert len(rows) == len(doc["sessions"]) and all(rows)
    if glossary:
        return {key: file(rows[key].get("SourcePath", rows[key].get("sourcePath")))
                for key in ("hanhua-history", "hanhua-same-title")}
    task = rows["video-history"]
    takes = []
    for take in task["versions"]:
        original = file(take["outputPath"])
        assert original["sha"] == take["outputSha256"].lower()
        takes.append(dict(id=take["id"], seed=take["request"]["settings"]["seed"], **original))
    return dict(selected=task["selectedVersionId"], last=file(task["lastOutputPath"]), takes=takes,
                references=[file(p) for p in task["referenceImagePaths"]],
                seeds=[task["seed"], rows["video-same-title"]["seed"]])


def identity_conflict(c, record, start, *, glossary):
    """Conflicting identities require visible recovery, even before a source is selected."""
    from operations import wait_for_workspace
    area = "hanhua" if glossary else "video"
    mode = "Hanhua" if glossary else "Video"
    active = "active_id" if glossary else "activeId"
    field = "HanhuaGlossaryText" if glossary else "VideoPromptInput"
    status = mode + "JobStatus"
    key = "glossary" if glossary else "identity"
    path = c.dir / f"local-chat/data/{area}-sessions.json"
    original, original_digest = {}, None

    def prepare_conflict(root):
        nonlocal original_digest
        prepare_exit(root, keep_versions=not glossary)
        original.update(run.get(path))
        broken = run.get(path)
        peer = next(s for s in broken["sessions"] if s["id"] == area + "-same-title")
        peer["id"] = area + "-history"
        run.put(path, broken)
        original_digest = digest(path.read_bytes())

    def drafts(doc):
        if not glossary:
            return {k: row["draftPrompt"] or "" for k, row in history_drafts(doc).items()}
        terms = {s.get("Id", s.get("id")): s.get("Glossary", s.get("glossary")) for s in doc["sessions"]}
        assert len(terms) == len(doc["sessions"]) and all(terms)
        return terms

    def enter(reopen):
        start(c, reopen, None if reopen else prepare_conflict)
        wait_for_workspace(c)
        if c.req("selected", "ModeSelector")["selectedElementId"] != mode + "ModeItem":
            c.click(mode + "ModeItem")

    def read_draft(expected):
        if glossary:
            c.open_hanhua_glossary()
        value = read(c, field, expected)
        if glossary:
            c.click("HanhuaGlossaryClose")
        return value

    enter(False)
    warning = read(c, status, "编号异常")
    proof = {}
    if glossary:
        c.open_hanhua_glossary()
        proof["editor"] = read(c, "HanhuaGlossaryEntryStatus", "编号异常")
        assert proof["editor"] == warning
    before = drafts(original)
    assets = identity_assets(original, c.dir, glossary)
    observed = digest(path.read_bytes())
    record(key + "-open", observed == original_digest and
           all(word in warning for word in ("原记录已保留", "新稿尚未保存", path.name)),
           dict(notice=warning, original=observed, drafts=before, assets=assets, **proof))
    draft = "lighthouse = 灯塔" if glossary else "另起一稿，画面移到山顶。"
    c.set_value(field, draft)
    assert read(c, field, draft) == draft
    if glossary:
        c.click("HanhuaGlossaryClose")
    run.gui.PostMessage(c.hwnd, run.con.WM_CLOSE, 0, 0)
    wait_until(c, lambda: "CloseKeepModelButton" in c.req("rects")["bounds"])
    c.req("click", "CloseKeepModelButton")
    refused = read(c, "ClosePromptMessage", "修复")
    c.click("CloseCancelButton")
    retained = read_draft(draft)
    observed = digest(path.read_bytes())
    record(key + "-veto", retained == draft and observed == original_digest
           and all(word in refused for word in ("编号", "取消", "未保存")),
           dict(notice=refused, original=observed, draft=retained))
    assert observed == original_digest and path.resolve().is_relative_to(c.dir.resolve()) and path.stat().st_nlink == 1
    run.put(path, original)
    normal_close(c)
    saved = run.get(path)
    saved_assets = identity_assets(saved, c.dir, glossary)
    enter(True)
    current = selected_id(c, mode + "SessionPicker")
    shown = read_draft(draft)
    proof = {}
    if glossary:
        row = next(s for s in saved["sessions"] if s["Id"] == current)
        assert row["SourcePath"] == ""
        proof["source"] = row["SourcePath"]
        # No source or job was ever chosen. The draft must also remain
        # reachable after switching to a real task and back in a narrow window.
        c.resize(620, 790)
        c.select("HanhuaSessionPicker", "hanhua-history")
        assert read_draft(before["hanhua-history"]) == before["hanhua-history"]
        c.select("HanhuaSessionPicker", current)
        assert read_draft(draft) == draft
    bounds = c.req("interactive-rects")["bounds"]
    stale = status in bounds and "编号异常" in read(c, status)
    normal_close(c)
    after = run.get(path)
    final_assets = identity_assets(after, c.dir, glossary)
    record(key + "-reopened", not stale and shown == draft and current not in before
           and current == saved[active] == after[active]
           and assets == saved_assets == final_assets
           and drafts(saved) == drafts(after) == {**before, current: draft},
           dict(active=current, drafts=drafts(after), shown=shown, stale=stale,
                savedAssets=saved_assets, assets=final_assets, **proof))
    check_idle(c)


def interrupted_history(c, record, start, handoff):
    """Start with a real sharing violation. Recover without replacing the unread library."""
    from contextlib import ExitStack
    import win32con
    import win32file
    from product_transfer import wait_for_source

    data = c.dir / "local-chat/data"
    path, book = data / "video-sessions.json", data / "creative-studio.json"
    with ExitStack() as locks:
        def setup(root):
            prepare_exit(root)
            doc = run.get(path)
            old = next(s for s in doc["sessions"] if s["id"] == "video-history")
            media = dict(mode=0, referenceImagePath=old["referenceImagePath"],
                         referenceImagePaths=old["referenceImagePaths"], refImageSize="match")
            parameters = dict(width=640, height=384, durationSeconds=8, steps=17, seed=623,
                              randomSeed=False, qualityMode="manual", automaticMedia=False, automaticDuration=False)
            old.update(draftSourceId="joined", previousDraft=dict(editor=dict(text="岸灯只在左侧。旧稿。"),
                                                                  media=media, parameters=parameters))
            run.put(path, doc)
            before.update(doc)
            handle = win32file.CreateFile(str(path), win32con.GENERIC_READ, 0, None, win32con.OPEN_EXISTING, 0, None)
            locks.callback(handle.Close)

        before = {}
        start(c, False, setup)
        read(c, "MessageInput", CHAT)
        c.click("VideoModeItem")
        wait_until(c, lambda: "StudioHomeCard" in c.req("interactive-rects")["bounds"])
        empty = selected_id(c, "VideoSessionPicker")
        assert empty and empty not in history_drafts(before)
    originals = history_drafts(before)
    ids = set(originals)
    assert ids == {"video-history", "video-empty", "video-same-title"}
    files = {p: digest(Path(p).read_bytes()) for p in originals["video-history"]["images"]}
    assert len(set(files.values())) == 2 and len({Path(p).name for p in files}) == 1
    reference = chat_values(c)["A"]["draftReference"]

    def check(key, target=None, *, ui=None, notice=None):
        check_idle(c)
        video = run.get(path)
        rows = history_drafts(video)
        trips = run.get(book)["trips"] if book.exists() else []
        chats = chat_values(c)
        intact = all(rows.get(sid) == row for sid, row in originals.items())
        ok = (intact and set(rows) == (ids | ({target} if target else set()))
              and video["activeId"] == (target or before["activeId"])
              and all(digest(Path(p).read_bytes()) == g for p, g in files.items())
              and chats["A"]["draftInput"] == CHAT and chats["A"]["draftReference"] == reference
              and chats["B"]["draftInput"] == OTHER and not chats["B"].get("draftReference"))
        if target:
            fresh = rows.get(target, {})
            ok = (ok and target not in ids and len(trips) == 1 and trips[0]["targetSession"] == target
                  and matches_selection(fresh, trips[0])
                  and fresh["durationSeconds"] == 5 and fresh["automaticDuration"] is True)
        else:
            ok = ok and not trips
        if ui is not None:
            ok = ok and ui == (target or before["activeId"])
        if notice is not None:
            ok = ok and "无法创建视频草稿" in notice
        record(key, ok, dict(active=video["activeId"], visible=ui, bootstrap=empty, rows=rows, trips=trips,
                             reference=chats["A"]["draftReference"], media=files, notice=notice))
        return ok

    check("handoff-unlocked" if handoff else "read-unlocked")
    if not handoff:
        normal_close(c)
        check("read-closed")
        start(c, True)
        c.click("VideoModeItem")
        visible = selected_id(c, "VideoSessionPicker")
        if visible == "video-history":
            assert read(c, "VideoPromptInput", ORIGINAL) == ORIGINAL
        check("read-reopened", ui=visible)
    else:
        c.click("ChatModeItem")
        with path.open("rb"):
            send_selection(c)
            mode = c.req("selected", "ModeSelector")["selectedElementId"]
            notice = read(c, "ChatWorkspaceStatus") if mode == "ChatModeItem" else mode
            ok = check("handoff-blocked", notice=notice)
        # Do not send a second copy if the rejected handoff already changed the library.
        if not ok:
            normal_close(c)
            return
        # The rejected command hides the toolbar but leaves the range selected.
        # Start a fresh selection as a person dragging over the passage would.
        assert c.req("select-rich-range", "", "前文不要。")["selected"] == "前文不要。"
        send_selection(c)
        target = run.get(path)["activeId"]
        wait_for_source(c, "文字指定 5 秒", target)
        check("handoff-retried", target, ui=selected_id(c, "VideoSessionPicker"))
        normal_close(c)
        start(c, True)
        c.click("VideoModeItem")
        wait_for_source(c, "文字指定 5 秒", target)
        assert read(c, "VideoPromptInput", SELECTION) == SELECTION
        check("handoff-reopened", target, ui=selected_id(c, "VideoSessionPicker"))
    normal_close(c)
    check_idle(c)


def legacy_job_read(c, record, start):
    """A denied command is not a draft. An actual edit must still veto exit until the jobs unlock."""
    from contextlib import ExitStack
    from PIL import Image
    import win32con
    import win32file
    from operations import wait_for_workspace

    data = c.dir / "local-chat/data"
    path, jobs = data / "hanhua-sessions.json", data / "hanhua-jobs.json"
    a, b, picture = "editor-a", "editor-b", "c" * 32
    picker = "HanhuaSessionPicker"
    submitted, edited, peer = "港 = 已提交", "港 = 甲手改", "港 = 乙保留"
    originals = {}

    def setup(root):
        (data / "ui-language.txt").write_text("zh-CN", encoding="utf-8")
        settings = run.get(data / "settings.json")
        assert settings["startup_model"] == "none" and not settings["use_memos"]
        (root / "no-worker").mkdir()
        run.put(data / "settings.json", dict(settings, hanhua_pack_root=str(root / "no-worker")))
        rows = []
        # Merely displaying an older multi-line glossary normalizes line endings.
        for key, color, text in [(a, "navy", submitted), (b, "maroon", peer + "\r\n")]:
            source = root / key / "same.png"
            source.parent.mkdir()
            Image.new("RGB", (128, 128), color).save(source)
            rows.append(dict(id=key, title=source.name, sourcePath=str(source), kind="image", engine="localQwen",
                             jobId="job-a" if key == a else None, glossary=text))
        run.put(path, dict(version=1, active_id=a, sessions=rows))
        run.put(jobs, dict(schema_version=1, jobs=[dict(id="job-a", kind="image", engine="localQwen", phase="ocr",
                                                       status="queued", source_path=rows[0]["sourcePath"])]))
        png = data / "generated-images" / (picture + ".png")
        png.parent.mkdir(exist_ok=True)
        Image.new("RGB", (128, 128), "teal").save(png)
        local = dict(origin="Disk", sha256=digest(png.read_bytes()), length=png.stat().st_size)
        run.put(data / "image-sessions.json", dict(activeId=picture, sessions=[
            dict(id=picture, state="Completed", prompt="插图", draft="原画手改稿", local=local, settings=dict(width=128, height=128))]))
        originals.update(sessions=digest(path.read_bytes()), jobs=digest(jobs.read_bytes()),
                         images=identity_images(), picture=local["sha256"])
        lock = win32file.CreateFile(str(jobs), win32con.GENERIC_READ, 0, None, win32con.OPEN_EXISTING, 0, None)
        locks.callback(lock.Close)

    def identity_images():
        return {key: digest((c.dir / key / "same.png").read_bytes()) for key in (a, b)}

    def enter():
        wait_for_workspace(c)
        c.click("HanhuaModeItem")
        wait_until(c, lambda: selected_id(c, picker) == a)

    def blocked_start():
        c.click("HanhuaComposerStartButton")
        return read(c, "HanhuaJobStatus", "无法保存")

    with ExitStack() as locks:
        start(c, False, setup)
        enter()
        warning = blocked_start()
        c.click("DeleteHanhuaSessionButton")
        assert choose(c)["result"] == "Primary"
        assert selected_id(c, picker) == a and digest(path.read_bytes()) == originals["sessions"]
        c.select(picker, b)
        c.select(picker, a)
        c.click("ImageDockButton")
        read(c, "ImagePrompt", "原画手改稿")
        c.click("StudioAction")
        wait_until(c, lambda: c.info("StudioToTranslation")["enabled"])
        c.click("StudioToTranslation")
        read(c, "StudioSendHint", "只新建草稿")
        assert choose(c)["result"] == "Primary"
        wait_until(c, lambda: c.info("ArtStudioProblem"))
        assert c.req("contains", "original translation jobs")["contains"]
        assert "未完成" in choose(c, "cancel")["title"]
        normal_close(c)
        book = data / "creative-studio.json"
        assert not book.exists() or not run.get(book)["trips"]
        assert not list((data / "creative-inputs").glob("*/*"))
        source = run.get(data / "image-sessions.json")
        assert source["activeId"] == picture and next(s["draft"] for s in source["sessions"] if s["id"] == picture) == "原画手改稿"
        assert digest((data / "generated-images" / (picture + ".png")).read_bytes()) == originals["picture"]
        record("job-lock-clean-exit", digest(path.read_bytes()) == originals["sessions"], dict(warning=warning, **originals))

        start(c, True)
        enter()
        c.open_hanhua_glossary()
        assert read(c, "HanhuaGlossaryText", submitted) == submitted
        c.set_value("HanhuaGlossaryText", edited)
        c.click("HanhuaGlossaryClose")
        blocked_start()
        run.gui.PostMessage(c.hwnd, run.con.WM_CLOSE, 0, 0)
        wait_until(c, lambda: "CloseKeepModelButton" in c.req("rects")["bounds"])
        c.req("click", "CloseKeepModelButton")
        refused = read(c, "ClosePromptMessage", "汉化记录未保存")
        c.click("CloseCancelButton")
        c.open_hanhua_glossary()
        assert read(c, "HanhuaGlossaryText", edited) == edited
        c.click("HanhuaGlossaryClose")
        record("job-lock-edited-veto", digest(path.read_bytes()) == originals["sessions"], refused)

    normal_close(c)
    saved = run.get(path)
    assert next(s["Glossary"] for s in saved["sessions"] if s["Id"] == b) == peer + "\r\n"
    start(c, True)
    enter()
    for key, value in [(a, edited), (b, peer), (a, edited)]:
        c.select(picker, key)
        c.open_hanhua_glossary()
        assert read(c, "HanhuaGlossaryText", value).rstrip("\r\n") == value
        c.click("HanhuaGlossaryClose")
    normal_close(c)
    for doc in [saved, run.get(path)]:
        request, = doc["queue"]
        assert request["SessionId"] == a and request["Glossary"] == submitted
        assert request["SourcePath"] == str(c.dir / a / "same.png")
        assert doc["active_id"] == a and len(doc["sessions"]) == 2
        assert {s["Id"]: s["Glossary"].rstrip("\r\n") for s in doc["sessions"]} == {a: edited, b: peer}
        assert all(s["SourcePath"] == str(c.dir / s["Id"] / "same.png") for s in doc["sessions"])
        assert {s["Id"]: s.get("JobId") for s in doc["sessions"]} == {a: "job-a", b: None}
    record("job-lock-reopened", digest(jobs.read_bytes()) == originals["jobs"] and
           identity_images() == originals["images"], dict(saved=saved, reopened=run.get(path)))
    check_idle(c)


def draft_exit(c, record, reopen):
    """Hold both history files across a workspace change and the first exit attempt."""
    data = c.dir / "local-chat/data"
    glossary = data / "hanhua-sessions.json"
    video = data / "video-sessions.json"
    new_line = "王 = 白鹤王"
    prompt = "蓝帆越过石桥，停在右侧。保持舷窗朝南。"
    c.click("HanhuaModeItem")
    c.select("HanhuaSessionPicker", "hanhua-history")
    c.open_hanhua_glossary()
    assert read(c, "HanhuaGlossaryText") == "王 = 国王"
    with glossary.open("rb"), video.open("rb"):
        c.select("HanhuaGlossaryList", "王 = 国王")
        c.set_value("HanhuaGlossaryTranslation", "白鹤王")
        c.click("HanhuaGlossarySaveEntry")
        assert read(c, "HanhuaGlossaryText") == new_line
        c.click("HanhuaGlossaryClose")
        c.click("VideoModeItem")
        c.select("VideoSessionPicker", "video-history")
        assert read(c, "VideoPromptInput") == ORIGINAL
        rail = "RailHistory_Video_video-history"
        compact = rail not in c.req("interactive-rects")["bounds"]
        entry = rail.replace("RailHistory_", "CompactHistory_") if compact else rail
        before = time.monotonic()
        c.req("set", "VideoPromptInput", prompt)
        if compact:
            c.req("click", "CompactHistoryButton")
            wait_until(c, lambda: entry in c.req("interactive-rects")["bounds"])
        c.req("click", entry)
        elapsed = time.monotonic() - before
        time.sleep(.45)
        text = read(c, "VideoPromptInput")
        record("history-during-edit", text == prompt and elapsed < .4 and selected(c)["draftPrompt"] == ORIGINAL,
               dict(current=text, seconds=elapsed, history=entry))
        run.gui.PostMessage(c.hwnd, run.con.WM_CLOSE, 0, 0)
        wait_until(c, lambda: "CloseKeepModelButton" in c.req("rects")["bounds"])
        c.req("click", "CloseKeepModelButton")
        kept = run.event.WaitForSingleObject(c.process, 1400) != 0
        warning = read(c, "ClosePromptMessage") if kept else ""
        record("exit-refused", kept and "视频草稿未保存" in warning, warning)
        if not kept:
            raise AssertionError("Exited with unsaved drafts")
        c.click("CloseCancelButton")
        assert read(c, "VideoPromptInput") == prompt
    normal_close(c)
    reopen()
    terms = {s["Id"]: s["Glossary"] for s in run.get(glossary)["sessions"]}
    active, other = selected(c), selected(c, "video-same-title")
    record("exit-reopened", terms == {"hanhua-history": new_line, "hanhua-same-title": "剣 = 圣剑"}
           and active["draftPrompt"] == prompt and active["steps"] == 14 and active["seed"] == 149
           and active["referenceImagePaths"] == [str(c.dir / f"ref-{i}/same.png") for i in (1, 2)]
           and other["draftPrompt"] == "旁稿独有，旧码头不动。" and other["seed"] == 791,
           dict(glossaries=terms, video=active, neighbor=other))
    normal_close(c)
    check_idle(c)


def prepare_legacy(root):
    """Old display kept both files even when only one body fitted in the saved input."""
    prepare_exit(root)
    data = root / "local-chat/data"
    path = data / "sessions.json"
    chat = run.get(path)
    wire = '潮位？\r\n\r\n<attached_file name="同名.txt">\r\n北埠\r\n</attached_file>'
    row = dict(label="你", text="潮位？\r\n\r\n附件：同名.txt、同名.txt")
    a = next(item for item in chat["sessions"] if item["id"] == "A")
    a.update(history=[dict(role="user", content=wire), dict(role="assistant", content="收到。")] * 2,
             transcript=[row, dict(label="AI", text="收到。")] * 2)
    run.put(path, chat)
    path = data / "video-sessions.json"
    videos = run.get(path)
    catalog = root / "runtime/video-model-profiles.json"
    profiles = run.get(catalog)
    for profile in profiles["profiles"]:
        assert profile["Media"]["nodeMaxReferenceImages"] >= 2
        profile["Media"]["maxReferenceImages"] = 2
    run.put(catalog, profiles)
    # This older draft has a fixed seed but inherits the default step count.
    videos["activeId"] = "video-same-title"
    peer = next(item for item in videos["sessions"] if item["id"] == videos["activeId"])
    peer.pop("steps", None)
    images = [str(root / f"ref-{i}/same.png") for i in (1, 2)]
    peer.update(conditioningMode="single_reference_image", referenceImagePath=images[0], referenceImagePaths=images)
    run.put(path, videos)


def profile_limits(root):
    catalog = run.get(root / "runtime/video-model-profiles.json")
    assert catalog["default_id"] == "minimax-h3" and len(catalog["profiles"]) == 2
    return {p["Id"]: p["Media"]["maxReferenceImages"] for p in catalog["profiles"]}


def legacy_profiles(root):
    # prepare_fixture regenerates service paths and ports before calling configure.
    # Carry only the saved limits, keyed by profile, into that new configuration.
    limits = profile_limits(root)
    assert limits == {"minimax-h3": 1, "alternate": 2}

    def restore(directory):
        configure_profiles(directory)
        path = directory / "runtime/video-model-profiles.json"
        catalog = run.get(path)
        for profile in catalog["profiles"]:
            profile["Media"]["maxReferenceImages"] = limits[profile["Id"]]
        run.put(path, catalog)
    return restore


def legacy_history(c, record, reopen):
    """Never offer an unsavable edit. A change to global defaults must respect sparse overrides."""
    key = "video-same-title"
    read(c, "MessageInput", CHAT)
    c.click("EditUserMessageButton")
    visible = c.req("interactive-rects")["bounds"]
    review = "ChatLegacyDifferences" in visible
    if review:
        choose(c, "cancel")
    elif "EditUserMessageInput" in visible:
        c.click("CancelEditUserMessageButton")
    record("legacy-ambiguous", review and read(c, "MessageInput") == CHAT, sorted(visible))

    for again, steps in ((False, 21), (True, 22)):
        if again:
            reopen()
            limits = profile_limits(c.dir)
            record("legacy-reopened-limits", limits == {"minimax-h3": 1, "alternate": 2}, limits)
        c.click("VideoModeItem")
        c.select("VideoSessionPicker", key)
        if not again:
            # A media choice must not turn the rest of the displayed defaults into overrides.
            c.click("ClearReference_image_图1")
            wait_until(c, lambda: "PreviewReference_image_图2" not in c.req("interactive-rects")["bounds"])
            c.select("VideoSessionPicker", "video-history")
            c.select("VideoSessionPicker", key)
        c.click("SettingsButton")
        c.click("VideoSettingsSectionItem")
        c.req("scroll-into-view", "VideoStepsSetting", "center")
        wait_until(c, lambda: "VideoStepsSetting" in c.req("rects")["bounds"])
        c.set_value("VideoStepsSetting", str(steps))
        c.click("HeaderSaveSettingsButton")
        wait_until(c, lambda: c.info("VideoModeItem")["enabled"])
        c.click("VideoModeItem")
        if "VideoPromptInput" not in c.req("rects")["bounds"]:
            c.select("VideoSessionPicker", key)
        open_parameters(c)
        current = (c.req("value", "VideoJobStepsSetting")["value"],
                   c.req("value", "VideoJobSeedSetting")["value"], c.toggle_state("VideoJobRandomSeedSetting")["isOn"])
        close_parameters(c)
        c.select("VideoSessionPicker", "video-history")
        if not again:
            c.click("SettingsButton")
            c.click("VideoSettingsSectionItem")
            c.expand("VideoProfileParametersExpander")
            field = "VideoProfileMaxReferenceImagesSetting"
            c.req("scroll-into-view", field, "center")
            c.set_value(field, "1")
            c.click("HeaderSaveSettingsButton")
            wait_until(c, lambda: c.info("VideoModeItem")["enabled"])
            profiles = run.get(c.dir / "runtime/video-model-profiles.json")["profiles"]
            assert [p["Media"]["maxReferenceImages"] for p in profiles] == [1, 2]
            c.click("VideoModeItem")
            if "VideoPromptInput" not in c.req("rects")["bounds"]:
                c.select("VideoSessionPicker", "video-history")
            open_parameters(c)
            shown = [c.req("value", f"VideoJob{name}Setting")["value"] for name in ("Steps", "Seed")]
            close_parameters(c)
            record("legacy-media-limit", shown == ["14", "149"], shown)
        c.select("VideoSessionPicker", key)
        normal_close(c)
        check_idle(c)
        active, other = selected(c, key), selected(c)
        old_chat = chat_values(c)["A"]
        record(f"legacy-defaults-{steps}", current == (str(steps), "791", False)
               and active["seed"] == 791 and not active["randomSeed"] and active.get("steps") is None
               and active["referenceImagePaths"] == [str(c.dir / "ref-2/same.png")]
               and active["referenceImagePath"] == active["referenceImagePaths"][0]
               and other["steps"] == 14 and other["seed"] == 149
               and profile_limits(c.dir) == {"minimax-h3": 1, "alternate": 2}
               and other["referenceImagePaths"] == [str(c.dir / f"ref-{i}/same.png") for i in (1, 2)]
               and old_chat["draftInput"] == CHAT and not old_chat.get("questionDraft")
               and [item.get("turnId") for item in old_chat["history"]] == [None] * 4,
               dict(shown=current, active=active, neighbor=other))


def exercise(exe, out, parts):
    results = dict(steps=[], pids=[], parts=list(parts), exe=str(exe),
                   core=digest((exe.parent / "QwenLocalChat.Core.dll").read_bytes()),
                   ui=digest((exe.parent / "QwenLocalChat.WinUI.dll").read_bytes()))
    def record(key, ok, detail):
        results["steps"].append(dict(key=key, ok=bool(ok), detail=detail))
        run.put(out / "receipt.json", results)
        print("PASS" if ok else "FAIL", key, flush=True)
    def start(c, new, setup=None):
        c.history = not new
        c.start(configure=setup or (configure_profiles if new else configure), preserve_settings=new)
        pid = run.proc.GetProcessId(c.process)
        assert run.proc.GetWindowThreadProcessId(c.hwnd)[1] == pid
        assert run.gui.GetClassName(c.hwnd) == "WinUIDesktopWin32WindowClass"
        if new:
            assert pid != results["pids"][-1]
        results["pids"].append(pid)
        c.resize(1120, 840)

    def preservation(c):
        check_video = bool(VIDEO_PARTS.intersection(parts))
        before_transfer = None
        for new in [False, True]:
            start(c, new)
            if new:
                if before_transfer is not None:
                    reopened = read_studio(c)
                    record("reopened-transfer", reopened == before_transfer, reopened)
                after_restart(c, record, parts)
                if before_transfer is not None:
                    studio_transfer(c, record, retry=before_transfer)
            else:
                if "quotes" in parts:
                    edit_quotes(c, record)
                if check_video:
                    edit_video(c)
                    if "presets" in parts:
                        presets(c, record)
                    else:
                        open_parameters(c)
                        c.select("VideoGenerationPresetPicker", "mine")
                        wait_until(c, lambda: selected(c).get("seed") == 149)
                        close_parameters(c)
                    if "reuse" in parts:
                        reuse(c, record)
                    if "transfer" in parts:
                        before_transfer = studio_transfer(c, record)
            normal_close(c)
            if not new and check_video:
                previous = selected(c)
                record("closed-video", intact_video(previous), previous)
                if before_transfer is not None:
                    closed = read_studio(c)
                    record("closed-transfer", closed == before_transfer, closed)
            check_idle(c)

        if before_transfer is not None:
            saved = read_studio(c)
            start(c, True)
            c.click("VideoModeItem")
            prompt = read(c, "VideoPromptInput", TRANSLATION)
            reopened = read_studio(c)
            record("retry-reopened-transfer", reopened == saved and len(saved["studio"]["trips"]) == 1
                   and selected_id(c, "VideoSessionPicker") == saved["active"] == saved["studio"]["trips"][0]["targetSession"]
                   and prompt.splitlines() == [TRANSLATION, "目标语言  简体中文"], reopened)
            normal_close(c)
            check_idle(c)

    def chat_fixture(c, blocked):
        origin = uuid.uuid4().hex
        def prepare_chat(root):
            configure(root, selection=True)
            data = root / "local-chat/data"
            attachment = root / "船型表.txt"
            attachment.write_text("原稿附件，保留。", encoding="utf-8")
            chats = run.get(data / "sessions.json")
            next(s for s in chats["sessions"] if s["id"] == "A")["draftAttachmentPaths"] = [str(attachment)]
            run.put(data / "sessions.json", chats)
            drafts = [dict(id=key, language="简体中文", text=value, changed="2026-12-27T10:00:00+00:00",
                           original=dict(area="Translation", session=key, item="source", caption="原文",
                                         version=digest(STUDIO_ORIGINAL.encode()), text=STUDIO_ORIGINAL))
                      for key, value in [(uuid.uuid4().hex, "未发送的旁译，保留河岸。"), (origin, TRANSLATION)]]
            run.put(data / "creative-studio.json", dict(translations=drafts, trips=[], returns=[]))
        start(c, False, prepare_chat)
        chat_transfer(c, record, lambda again: start(c, again), lambda: normal_close(c), blocked, origin)

    name = "PreservedDraft" + uuid.uuid4().hex
    desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
    def run_fixture(folder, test):
        root = out / folder
        c = run.Client(exe, root, False, history=True, desktop=(name, desktop))
        c.extra_env["LOCAL_AI_USER_ROOT"] = str(root / "private")
        c.extra_env["LOCAL_AI_NO_NETWORK"] = "1"
        try:
            test(c)
        finally:
            c.stop()

    try:
        # Each handoff starts in its own library without links.
        if set(parts) - {"selection", "draft-exit", "legacy-history", JOB_READ, *CHAT_TRANSFERS, *HISTORY_CASES}:
            run_fixture("fixture", preservation)
        if JOB_READ in parts:
            run_fixture(JOB_READ, lambda c: legacy_job_read(c, record, start))
        if "selection" in parts:
            run_fixture("selection-fixture", lambda c: selection_transfer(c, record, start))
        if "draft-exit" in parts:
            def verify_exit(c):
                start(c, False, prepare_exit)
                draft_exit(c, record, lambda: start(c, True))
            run_fixture("draft-exit", verify_exit)
        if "legacy-history" in parts:
            def verify_legacy(c):
                start(c, False, prepare_legacy)
                legacy_history(c, record, lambda: start(c, True, legacy_profiles(c.dir)))
            run_fixture("legacy-history", verify_legacy)
        for part in CHAT_TRANSFERS:
            if part in parts:
                run_fixture(part, lambda c: chat_fixture(c, part.removeprefix("chat-")))
        for part in HISTORY_CASES:
            if part not in parts:
                continue
            if part in ("history-identity", "history-glossary"):
                run_fixture(part, lambda c: identity_conflict(c, record, start, glossary=part == "history-glossary"))
            else:
                run_fixture(part, lambda c: interrupted_history(c, record, start, part == "history-transfer"))
        assert results["steps"] and all(item["ok"] for item in results["steps"]), "See individual operations"
        results["status"] = "PASS"
    except BaseException:
        results.update(status="FAIL", error=traceback.format_exc())
        raise
    finally:
        run.close_desktop(desktop)
        run.put(out / "receipt.json", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--parts", "--case", nargs="+", choices=(*PARTS, JOB_READ), default=PARTS,
                        help="Only run these checks (default: release suite; history-job-read is opt-in).")
    opts = parser.parse_args()
    opts.out.mkdir(parents=True, exist_ok=False)
    exercise(opts.exe, opts.out, opts.parts)
