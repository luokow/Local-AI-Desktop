"""API editor layout, popup choices and unsaved local settings on private windows.

Run with --exe STAGED_EXE --out NEW_DIR beside the project's existing probes.
Pass --candidate-version for .109 through .111 or .113. The default is 1.0.14.108.
Use --discovery-only with .109 through .111 or .113 for the separate narrow bilingual confirmation check.
No sends. Only the setup process can type synthetic credentials. Only later
processes can capture review images. No password inspection is used.
"""
import argparse
from contextlib import ExitStack
import hashlib
from pathlib import Path
import re
import tempfile
import traceback
import uuid

from PIL import Image

import chat_api as api
import chat_api_catalog as catalog
from chat_api import wait, require
import interface_language as language
import run
import settings_layout as layout


SVC, MODEL, PRESET = "ChatApiServicePicker", "ChatApiModelPicker", "ChatApiPresetBox"
LIMIT, TEMP, STREAM = "ChatApiMaxTokens", "ChatApiTemperature", "ChatApiStream"
ADDRESS, NAME, ID = "ChatApiAddress", "ChatApiName", "ChatApiModel"
FIELDS = (SVC, MODEL, PRESET, NAME, ADDRESS, ID, "ChatApiKey", LIMIT, TEMP, STREAM)
SAVE, CANCEL, RESET = "ChatApiApply", "ChatApiCancel", "ChatApiResetDraft"
HINT = "ChatApiReplacementHint"
TOGGLE = "StreamResponsesSetting"
TITLE = "Amber"
M1, M2 = "quartz", "jasper"
WIDE = ("zh-CN", "pine", 14, layout.WIDE_VIEWPORT, "#24624F")
NARROW = ("en-US", "orbit", 22, layout.NARROW_VIEWPORT, "#BDACEB")
NARROW_ZH = ("zh-CN", *NARROW[1:])
FETCH, TRY = "ChatApiFetchButton", "ChatApiTryButton"
CAPTION, BACK, CONFIRM = "ChatApiTryCaption", "ChatApiCancelTryButton", "ChatApiConfirmTryButton"
PROMPT = (CAPTION, BACK, CONFIRM)
LABELS = {
    "zh-CN": {FETCH: "测试连接并获取模型", TRY: "测试模型…", BACK: "取消测试", CONFIRM: "发送测试消息"},
    "en-US": {FETCH: "Test connection & list models", TRY: "Test model…",
              BACK: "Cancel test", CONFIRM: "Send test message"},
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text(c, key):
    # Whitelist the only editor text values used by the probe.
    require(key in (ADDRESS, NAME, ID, LIMIT, TEMP, HINT, "ChatApiConfirmText",
                    "ChatApiServiceHint", "SettingsPageTitle", CAPTION), "unapproved_text_control")
    value = c.req("value", key)["value"]
    require(not any(token in value for token in api.KEYS.values()), "private_text_in_control")
    return value


def selected(c, key):
    return c.req("selected", key).get("id")


def pick(c, key, tag, record):
    result = c.popup_select(key, tag)
    require(result.get("popupOpened") and result.get("route") == "uia-popup-selection-item"
            and result.get("selected") == tag and selected(c, key) == tag
            and not c.info(key)["expanded"], "popup_did_not_select_" + key)
    record["popups"].append(dict(control=key, tag=tag, closedBySelection=result["closedBySelection"],
                                 probeCollapsed=result["forcedTestCollapse"]))


def pairs(c, row, stacked):
    rects = c.req("rects")["bounds"]
    require(all(k in rects for k in row), "row_not_present_" + row[0])
    for left, right in zip(row, row[1:]):
        a, b = rects[left], rects[right]
        if stacked:
            require(a["y"] + a["h"] <= b["y"] + 1, "expected_vertical_flow_" + left)
        else:
            require(layout.right(a) <= b["x"] + 1 and abs(a["y"] - b["y"]) <= 5,
                    "expected_horizontal_flow_" + left)
    return [rects[k] for k in row]


def visible(c, key):
    return key in c.req("rects")["bounds"]


def verify_replacement(message, lang, duplicate):
    parts = {
        ("zh-CN", False): ("替换", "放弃", "添加模型"),
        ("en-US", False): ("replace", "discard", "add model"),
        ("zh-CN", True): ("已保存", "放弃", "已存模型"),
        ("en-US", True): ("already saved", "discard", "saved model"),
    }
    require(all(piece in message.lower() for piece in parts[lang, duplicate]), "missing_id_guidance")
    if duplicate:
        require("替换" not in message and "replace" not in message.lower(), "duplicate_must_not_promise_replacement")


def verify_prompt(prompt, authority, lang):
    # A prefix of a different port or a longer model ID must not count as a match.
    for token in (authority, M1):
        require(re.search(r"(?<![A-Za-z0-9._/-])" + re.escape(token) + r"(?![A-Za-z0-9_/-]|\.[A-Za-z0-9])", prompt),
                "wrong_trial_target")
    notice = r"(?<!不)可能计费" if lang == "zh-CN" else r"\bCharges may apply\b"
    require(re.search(notice, prompt), "missing_trial_cost")


def check_separation(rects):
    # ChipWrapPanel may stack buttons or leave them on a single line.
    for first, a in rects.items():
        for second, b in rects.items():
            if first >= second:
                continue
            overlap_x = min(layout.right(a), layout.right(b)) - max(a["x"], b["x"])
            overlap_y = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            require(min(overlap_x, overlap_y) <= 1, "overlapping_" + first + "_" + second)


class Editor:
    def __init__(self, c, out, case, report, capture_allowed):
        self.c, self.out, self.report = c, out, report
        self.lang, self.palette, self.font, self.size, self.accent = case
        self.capture_allowed = capture_allowed
        self.record = dict(language=self.lang, palette=self.palette, font=self.font, size=self.size,
                           scrolls=[], controls=[], popups=[], images=[], rows={})
        report["windows"].append(self.record)

    def phase(self, tag):
        self.report["stage"] = self.lang + "-" + tag
        run.put(self.out / "receipt.json", self.report)

    def reach(self, key, *, static=False, center=False):
        c = self.c
        wait(lambda: visible(c, key), "missing_" + key)
        before = c.req("rects")["bounds"][key]
        area = layout.settings_layout(c)["contentViewport"]
        if center or not layout.contains(area, before, 1):
            c.req("scroll-into-view", key, "center")
            box = layout.wait_for_settled_bounds(c, key)
            self.record["scrolls"].append(dict(control=key, before=before["y"], after=box["y"]))
        else:
            box = before
        snapshot = layout.settings_layout(c)
        viewport = snapshot["contentViewport"]
        evidence = dict(control=key, rect=box, viewport=viewport)
        self.record["controls"].append(evidence)
        require(box["w"] > 0 and box["h"] > 0 and layout.contains(viewport, box, 1)
                and layout.contains(snapshot["window"], box, 1), "cannot_reach_" + key)
        if not static:
            # Text inputs and pickers have native headers. Hit the field below its header.
            low = key in FIELDS
            x, y = box["x"] + box["w"] * .5, box["y"] + box["h"] * (.75 if low else .5)
            target = c.req("hit-test-point", key, f"{x:.3f},{y:.3f}")
            evidence["ownsFirst"] = target["ownsFirst"]
            require(target["ownsFirst"], "obscured_" + key)
            evidence["ownsPoint"] = [round(x, 2), round(y, 2)]
        return box

    def press(self, key):
        self.reach(key)
        api.click(self.c, key)

    def choose(self, key, tag):
        self.reach(key)
        pick(self.c, key, tag, self.record)

    def change(self, key, value):
        self.reach(key)
        self.c.set_value(key, value)
        require(text(self.c, key) == value, "editor_input_not_retained_" + key)

    def frame(self, name, anchor, *, together=(), static_anchor=False):
        c = self.c
        pid = run.proc.GetProcessId(c.process)
        require(self.capture_allowed and pid == self.record["pid"] and pid != self.report["windows"][0]["pid"],
                "credential_setup_not_capturable")
        require(not visible(c, RESET), "unsaved_editor_not_capturable")
        self.reach(anchor, center=True, static=static_anchor)
        if together:
            view = layout.settings_layout(c)
            rects = c.req("rects")["bounds"]
            require(all(k in rects and layout.contains(view["contentViewport"], rects[k], 1)
                        and layout.contains(view["window"], rects[k], 1) for k in together),
                    "fields_not_together_" + name)
        path = self.out / f"{self.lang}-{name}.png"
        c.shot(path)
        with Image.open(path) as picture:
            width, height = picture.size
            require(width > 100 and height > 100 and max(hi - lo for lo, hi in picture.convert("RGB").getextrema()) > 20,
                    "empty_review_frame")
        self.record["images"].append(dict(file=path.name, sha256=digest(path), width=width, height=height,
                                          anchor=anchor))
        if together:
            self.record["images"][-1].update(viewport=view["contentViewport"],
                                             fieldRects={k: rects[k] for k in together})

    def launch(self):
        c = self.c
        self.phase("launch")
        data = c.dir / "local-chat/data"
        run.put(data / "reading-layout.json", dict(UiFontSize=self.font, InputFontSize=20, InterfaceMotion=False))
        run.put(data / "appearance.json", dict(PaletteId=self.palette, ArtworkId=self.palette, IconId=self.palette))
        c.start()
        language.wait_for_workspace(c)
        c.resize(*self.size, allow_offscreen=self.lang == "zh-CN")
        wait(lambda: api.INPUT in api.bounds(c) and selected(c, "SessionPicker") == "A"
             and api.value(c, api.INPUT) == api.LOCAL_FIRST, "chat_not_restored")
        self.record.update(pid=run.proc.GetProcessId(c.process), dpi=c.dpi, hwnd=c.hwnd)

    def close(self):
        language.normal_close(self.c)
        self.record["normalExit"] = True

    def assert_model(self, service, index, endpoint, model):
        c = self.c
        require(selected(c, SVC) == service and selected(c, MODEL) == index
                and selected(c, PRESET) == "0" and text(c, ID) == model and text(c, NAME) == TITLE
                and text(c, ADDRESS) == endpoint.address + "/chat/completions", "wrong_service_or_model")
        expected = ("384", "0.35", "2") if model == M2 else ("", "", "0")
        require((text(c, LIMIT), text(c, TEMP), selected(c, STREAM)) == expected, "options_changed")
        require(not visible(c, RESET), "opened_saved_item_dirty")

    def add_service(self, endpoint):
        c = self.c
        require(not self.capture_allowed and endpoint.address.startswith("http://127.0.0.1:")
                and selected(c, PRESET) == "0", "only_local_fixture_allowed")
        self.change(NAME, TITLE)
        self.change(ADDRESS, endpoint.address)
        self.change(ID, M1)
        self.reach("ChatApiKey")
        self.reach(SAVE)
        require(text(c, ADDRESS) == endpoint.address and selected(c, PRESET) == "0", "wrong_target_before_key")
        require(c.req("fixture-chat-api-key", "ChatApiKey", endpoint.site) is True, "key_input_failed")
        c.click(SAVE)
        self.pending_local()

    def pending_local(self):
        c = self.c
        wait(lambda: visible(c, "ChatApiOpen") and not visible(c, CANCEL), "api_save_closed_pending_settings")
        require(c.toggle_state(TOGGLE)["isOn"] and run.get(c.dir / "local-chat/data/settings.json")["stream_responses"] is False,
                "api_save_committed_or_lost_pending_local_toggle")
        self.record["pendingChecks"] = self.record.get("pendingChecks", 0) + 1

    def prepare_primary(self, a):
        self.phase("pending-local-setting")
        c = self.c
        language.open_settings(c, "TextSettingsSectionItem", TOGGLE)
        require(not c.toggle_state(TOGGLE)["isOn"] and c.toggle(TOGGLE)["isOn"], "local_edit_missing")
        self.press("ChatApiOpen")
        self.add_service(a)
        scope = api.chat(api.sessions(c.dir), "A")["apiScopeId"]
        require(scope, "missing_primary_scope")
        return scope

    def prepare_catalog(self, a, b):
        one = self.prepare_primary(a)
        c = self.c
        self.phase("add-model")
        self.press("ChatApiOpen")
        self.assert_model("0", "0", a, M1)
        self.press("ChatApiAddModel")
        require(not visible(c, ADDRESS) and not text(c, ID), "model_needs_an_unsaved_form")
        self.change(ID, M2)
        self.change(LIMIT, "384")
        self.change(TEMP, "0.35")
        self.choose(STREAM, "2")
        self.press(SAVE)
        self.pending_local()
        two = api.chat(api.sessions(c.dir), "A")["apiScopeId"]
        self.phase("add-same-name-service")
        self.press("ChatApiOpen")
        self.assert_model("0", "1", a, M2)
        self.press("ChatApiNewService")
        self.add_service(b)
        three = api.chat(api.sessions(c.dir), "A")["apiScopeId"]
        require(all((one, two, three)) and len({one, two, three}) == 3, "scope_collision")
        self.press("ChatApiOpen")
        self.assert_model("1", "0", b, M1)
        self.choose(SVC, "0")
        require(selected(c, MODEL) is None and not visible(c, SAVE), "ambiguous_model_selected")
        self.choose(MODEL, "1")
        self.assert_model("0", "1", a, M2)
        self.press(SAVE)
        self.pending_local()
        return two

    def finish_setup(self, scope):
        c = self.c
        self.reach(TOGGLE)
        require(not c.toggle(TOGGLE)["isOn"], "could_not_undo_local_edit")
        api.click(c, "CloseSettingsButton")
        wait(lambda: not visible(c, "CloseSettingsButton"), "pending_settings_not_clean_after_undo")
        require(api.chat(api.sessions(c.dir), "A")["apiScopeId"] == scope, "selected_model_not_saved")

    def confirm_delete(self, button, endpoint, model=None):
        c = self.c
        self.press(button)
        layout.wait_for_settled_bounds(c, "ChatApiConfirmText")
        self.reach("ChatApiConfirmText", static=True)
        prompt = text(c, "ChatApiConfirmText")
        require(TITLE in prompt and endpoint.authority in prompt
                and ((model in prompt) if model else ("全部 1 个模型" in prompt or "all its models (1)" in prompt)),
                "wrong_delete_target")
        self.reach("ChatApiConfirmForget")
        require(c.info("ChatApiConfirmForget")["label"] == ("确认删除" if self.lang == "zh-CN" else "Confirm deletion"),
                "confirmation_language")
        self.reach("ChatApiKeep")
        buttons = c.req("rects")["bounds"]
        stacked = abs(buttons["ChatApiKeep"]["y"] - buttons["ChatApiConfirmForget"]["y"]) > 5
        self.record["rows"][button] = pairs(c, ("ChatApiKeep", "ChatApiConfirmForget"), stacked)
        if model and self.lang == "en-US":
            self.frame("confirm-model", "ChatApiConfirmForget")
        self.press("ChatApiKeep")
        wait(lambda: not visible(c, "ChatApiConfirmForget"), "confirmation_not_cancelled")

    def inspect_id_edit(self, original, draft, *, duplicate):
        c = self.c
        require(not visible(c, HINT), "hint_before_model_edit")
        self.change(ID, draft)
        self.reach(HINT, static=True, center=True)
        verify_replacement(text(c, HINT), self.lang, duplicate)
        self.reach(SAVE)
        view = layout.settings_layout(c)
        rects = c.req("rects")["bounds"]
        require(all(k in rects and layout.contains(view["contentViewport"], rects[k], 1)
                    and layout.contains(view["window"], rects[k], 1) for k in (HINT, SAVE)),
                "id_guidance_not_with_save")
        pair = {k: rects[k] for k in (HINT, SAVE)}
        check_separation(pair)
        self.change(ID, " " + original + " ")
        require(not visible(c, HINT), "equivalent_model_id_warned")
        self.change(ID, original)
        require(not visible(c, HINT) and not visible(c, RESET), "hint_or_draft_after_revert")
        self.record["idGuidance"] = dict(duplicate=duplicate, localized=True, reverted=True,
                                         viewport=view["contentViewport"], pair=pair)

    def inspect(self, a, b):
        c = self.c
        english = self.lang == "en-US"
        self.phase("open-chat-editor")
        api.editor(c)
        layout.wait_for_settled_bounds(c, SVC)
        initial = layout.settings_layout(c)
        self.record.update(window=initial["window"], viewport=initial["contentViewport"], scale=initial["scale"])
        width = initial["window"]["w"]
        require(400 <= width <= 550 if english else width >= 1250, "unexpected_viewport")
        require(text(c, "SettingsPageTitle") == ("Settings" if english else "设置")
                and c.info(SAVE)["label"] == ("Save and use in this chat" if english else "保存并用于此对话"),
                "wrong_interface_language")
        self.assert_model("0", "1", a, M2)
        # One XAML-root DIP snapshot before scrolling. For the password field only
        # record geometry, never its contents. reach() checks each control in view.
        rects = c.req("rects")["bounds"]
        require(all(k in rects for k in FIELDS), "saved_field_rect_missing")
        self.record["savedFieldRects"] = {k: rects[k] for k in FIELDS}
        for field in (ADDRESS, ID, LIMIT, TEMP):
            font = c.req("text-layout", field)["font"]
            self.record.setdefault("realizedFont", {})[field] = font
            require(abs(font - self.font) < .1, "input_font_mismatch_" + field)
        applied = c.text_selection_colors(ADDRESS)
        self.record["addressBrush"] = applied
        require((applied["resources"]["accent"] or "").upper() == self.accent
                and applied["selectionHighlight"], "theme_not_applied")
        for row in ((SVC, MODEL), (PRESET, NAME), (LIMIT, TEMP, STREAM)):
            self.record["rows"][row[0]] = pairs(c, row, english)
        self.phase("service-and-parameters")
        for key in (SVC, MODEL, "ChatApiAddModel", "ChatApiNewService", PRESET, NAME, ADDRESS, ID, "ChatApiKey"):
            self.reach(key)
        self.frame("service", SVC if english else ID)
        if english:
            self.frame("name-address", ADDRESS, together=(NAME, ADDRESS))
        for key in (LIMIT, TEMP, STREAM, SAVE, "ChatApiLocal", CANCEL, "ChatApiRemoveModel", "ChatApiForget"):
            self.reach(key)
        if english:
            self.frame("options", TEMP)
        if self.report.get("expectedCandidateVersion") in ("1.0.14.111", "1.0.14.113"):
            self.inspect_id_edit(M2, M1, duplicate=True)
            self.assert_model("0", "1", a, M2)
        self.phase("delete-confirmations")
        self.confirm_delete("ChatApiRemoveModel", a, M2)
        self.assert_model("0", "1", a, M2)
        self.choose(SVC, "1")
        self.assert_model("1", "0", b, M1)
        self.confirm_delete("ChatApiForget", b)
        self.assert_model("1", "0", b, M1)
        self.phase("model-draft")
        self.press("ChatApiAddModel")
        require(not visible(c, ADDRESS) and not text(c, ID) and selected(c, STREAM) == "0",
                "new_model_implicitly_reused_selection")
        self.change(ID, "temporary-draft")
        self.change(LIMIT, "112")
        self.choose(STREAM, "1")
        require(c.info(RESET)["label"] == ("Reset form" if english else "重置表单"), "wrong_new_model_reset_label")
        self.press(RESET)
        require(not text(c, ID) and not text(c, LIMIT) and selected(c, STREAM) == "0", "options_reset_failed")
        self.press("ChatApiNewService")
        self.phase("unsaved-presets")
        require(not text(c, ADDRESS) and not text(c, ID), "service_form_not_empty")
        # Inspect template values only. These URLs are never saved and there is no key in this process.
        for index, url in (("1", "https://api.openai.com/v1"), ("3", "https://api.anthropic.com/v1"),
                           ("4", "https://generativelanguage.googleapis.com/v1beta"), ("0", "")):
            self.choose(PRESET, index)
            require(text(c, ADDRESS) == url and ("4096" in text(c, "ChatApiServiceHint")) == (index == "3"),
                    "preset_url_or_limit_hint_" + index)
            self.record.setdefault("presets", []).append(dict(index=index, templateMatches=True,
                                                               default4096=index == "3"))
        self.press(CANCEL)
        wait(lambda: not visible(c, "CloseSettingsButton"), "cancel_did_not_close")
        if english:
            require(any(abs(row["after"] - row["before"]) >= 50 for row in self.record["scrolls"]),
                    "narrow_scroll_not_exercised")

    def check_trial_buttons(self, *keys):
        for key in keys:
            self.reach(key)
            info = self.c.info(key)
            require(info["enabled"] and info["label"] == LABELS[self.lang][key], "wrong_action_" + key)

    def inspect_discovery(self, a):
        c = self.c
        self.phase("narrow-model-actions")
        api.editor(c)
        layout.wait_for_settled_bounds(c, SVC)
        initial = layout.settings_layout(c)
        font = c.req("text-layout", ID)["font"]
        self.record.update(window=initial["window"], viewport=initial["contentViewport"],
                           scale=initial["scale"], realizedFont={ID: font})
        require(400 <= initial["window"]["w"] <= 550 and abs(font - 22) < .1, "not_narrow_large_text")
        require(text(c, "SettingsPageTitle") == ("Settings" if self.lang == "en-US" else "设置"),
                "wrong_interface_language")
        self.assert_model("0", "0", a, M1)
        field = c.info(ID)
        require(field["enabled"] and not field["readOnly"], "cannot_edit_model_id")
        if self.report.get("expectedCandidateVersion") in ("1.0.14.111", "1.0.14.113"):
            self.inspect_id_edit(M1, "manual-entry", duplicate=False)
        else:
            self.change(ID, "manual-entry")
            self.change(ID, M1)
        self.assert_model("0", "0", a, M1)
        self.record["manualRestored"] = True
        require(not set(PROMPT).intersection(api.bounds(c)) and not a.rows, "premature_trial")
        self.frame("model-actions", "ChatApiKey", together=(ID, "ChatApiKey", FETCH, TRY))
        check_separation(self.record["images"][-1]["fieldRects"])
        self.check_trial_buttons(FETCH, TRY)

        self.phase("narrow-trial-warning")
        self.press(TRY)
        wait(lambda: set(PROMPT) <= api.bounds(c).keys(), "missing_trial_confirmation")
        layout.wait_for_settled_bounds(c, CAPTION)
        verify_prompt(text(c, CAPTION), a.authority, self.lang)
        require(not a.rows and not visible(c, "ChatApiStopTestButton"), "connected_before_confirmation")
        self.frame("trial-warning", "ChatApiTryConfirmation", together=PROMPT, static_anchor=True)
        check_separation(self.record["images"][-1]["fieldRects"])
        self.check_trial_buttons(BACK, CONFIRM)
        self.record["trial"] = dict(targetMatched=True, costVisible=True, beforeCancel=len(a.rows))
        require(not a.rows, "connected_while_confirming")
        self.phase("narrow-trial-cancel")
        self.press(BACK)
        wait(lambda: not set(PROMPT).intersection(api.bounds(c)), "trial_confirmation_still_visible")
        self.assert_model("0", "0", a, M1)
        self.check_trial_buttons(FETCH, TRY)
        require(not a.rows and not visible(c, "ChatApiStopTestButton"), "connected_on_cancel")
        self.record["trial"].update(cancelled=True, afterCancel=len(a.rows))
        self.press(CANCEL)
        wait(lambda: not visible(c, "CloseSettingsButton"), "cancel_did_not_close")

    def switch_to_english(self):
        self.phase("language-change")
        c = self.c
        language.open_settings(c, "GeneralSettingsSectionItem", "InterfaceLanguagePicker")
        require(selected(c, "InterfaceLanguagePicker") == "zh-CN", "expected_chinese_before_switch")
        self.choose("InterfaceLanguagePicker", "en-US")
        preference = c.dir / "local-chat/data/ui-language.txt"
        wait(lambda: preference.read_text(encoding="utf-8").strip() == "en-US", "language_not_persisted")
        api.click(c, "CloseSettingsButton")
        wait(lambda: not visible(c, "CloseSettingsButton"), "language_settings_not_closed")


def note_unexpected(row, method, path, headers):
    # TCP accept already failed the check. Never save a URL, header value, or body.
    if row["expected"]:
        return
    kind = {("GET", "/health"): "health", ("GET", "/system_stats"): "video-health",
            ("GET", "/v1/models"): "models", ("POST", api.CHAT_PATH): "chat-post"}.get((method, path), "other")
    row["unexpected"] = dict(kind=kind, authorization="Authorization" in headers,
                             bodyDeclared="Transfer-Encoding" in headers or headers.get("Content-Length") not in (None, "0"))


class LayoutHandler(api.Handler):
    def parse_request(self):
        if not super().parse_request():
            return False
        note_unexpected(self.server.current[0], self.command, self.path, self.headers)
        return True


def check_ports(profiles, endpoints):
    ports = {profiles["model-service.json"]["port"]}
    ports.update(p["service"]["port"] for p in profiles["model-profiles.json"]["profiles"])
    ports.update(p["Service"]["port"] for p in profiles["video-model-profiles.json"]["profiles"])
    listeners = {key: service.server_address[1] for key, service in endpoints.items()}
    require(len(set(listeners.values())) == len(endpoints) and ports.isdisjoint(listeners.values()),
            "listener_collision")
    return dict(models=sorted(ports), listeners=listeners)


def journey(exe, root, report, *, discovery=False):
    name = "LocalAIChatApiLayout" + uuid.uuid4().hex
    with ExitStack() as stack:
        desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
        stack.callback(run.close_desktop, desktop)
        # Local models are deliberately offline. Bind both API receivers first
        # so a startup health probe cannot use a recycled fixture port.
        a = stack.enter_context(api.endpoint("A", report["A"]))
        b = stack.enter_context(api.endpoint("B", report["B"]))
        a.RequestHandlerClass = b.RequestHandlerClass = LayoutHandler
        client = api.PrivateClient(exe, root, False, desktop=(name, desktop))
        client.prepare_fixture()
        settings = api.seed(root)
        data = root / "local-chat/data"
        (data / "ui-language.txt").write_text("zh-CN", encoding="utf-8")
        profiles = {root / "runtime" / f: run.get(root / "runtime" / f)
                    for f in ("model-service.json", "model-profiles.json", "video-model-profiles.json")}
        report["ports"] = check_ports({p.name: value for p, value in profiles.items()}, {"A": a, "B": b})
        stack.callback(client.stop)
        setup = Editor(client, root.parent, WIDE, report, False)
        setup.launch()
        scope = setup.prepare_primary(a) if discovery else setup.prepare_catalog(a, b)
        setup.finish_setup(scope)
        setup.close()
        require(not a.rows and not b.rows, "unexpected_connection_during_setup")
        api.protected(root, settings, profiles, 0)
        vault = data / "chat-api.bin"
        before = digest(vault)
        report.update(vaultSha256=before, selectionSha256=hashlib.sha256(scope.encode()).hexdigest())
        for case in ((NARROW_ZH, NARROW) if discovery else (WIDE, NARROW)):
            if discovery:
                (data / "ui-language.txt").write_text(case[0], encoding="utf-8")
            editor = Editor(client, root.parent, case, report, True)
            editor.launch()
            if discovery:
                editor.inspect_discovery(a)
            else:
                editor.inspect(a, b)
                if case == WIDE:
                    editor.switch_to_english()
            editor.close()
            api.protected(root, settings, profiles, 0)
            owner = api.chat(api.sessions(root), "A")
            require(owner.get("apiScopeId") == scope and len(owner["history"]) == 2
                    and digest(vault) == before, "cancel_or_review_changed_persisted_data")
            require(not a.rows and not b.rows, "unexpected_fixture_connection")
    require(not report["A"] and not report["B"], "late_fixture_connection")
    counts = [0, 2, 2] if discovery else [0, 1, 4]
    require(len(report["windows"]) == 3 and all(w.get("normalExit") for w in report["windows"])
            and [len(w["images"]) for w in report["windows"]] == counts, "incomplete_windows")


def inputs():
    return {f.name: digest(f) for f in (Path(__file__), Path(api.__file__), Path(catalog.__file__),
                                        Path(layout.__file__), Path(language.__file__), Path(run.__file__), run.HOOK)}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--discovery-only", action="store_true",
                        help="Only run the .109 through .111 model test confirmation layout on narrow windows")
    args = catalog.parse_probe_args(parser, argv)
    if args.discovery_only and args.candidate_version not in catalog.DISCOVERY_VERSIONS:
        parser.error("--discovery-only requires --candidate-version " + ", ".join(catalog.DISCOVERY_VERSIONS))
    return parser, args


def main():
    parser, args = parse_args()
    out = catalog.single_output(parser, args)
    out.mkdir(parents=True, exist_ok=False)
    receipt = out / "receipt.json"
    report = dict(status="RUNNING", case="api-layout", stage="preflight", windows=[], A=[], B=[],
                  expectedCandidateVersion=args.candidate_version, layoutVerified=False)
    if args.discovery_only:
        report.update(case="api-layout-discovery", discoveryLayoutVerified=False)
    run.put(receipt, report)
    try:
        require(__debug__, "python_optimization_not_supported")
        exe = catalog.single_candidate(args.exe, out)
        report.update(target=api.identity(exe), sha256=inputs())
        require(catalog.matches_version(report["target"], args.candidate_version),
                "expected_" + args.candidate_version.rsplit(".", 1)[-1])
        report["stage"] = "setup"
        with tempfile.TemporaryDirectory(prefix="private-layout-", dir=out) as tmp:
            journey(exe, Path(tmp), report, discovery=args.discovery_only)
        require(not Path(tmp).exists() and api.identity(exe) == report["target"] and inputs() == report["sha256"],
                "unreleased_root_or_changed_inputs")
        report.update(status="PASS", stage="complete", temporaryRootReleased=True)
        report["discoveryLayoutVerified" if args.discovery_only else "layoutVerified"] = True
    except (Exception, KeyboardInterrupt) as error:
        reason = str(error) if isinstance(error, (api.ProbeError, catalog.CheckError)) else type(error).__name__
        report.update(status="FAIL", reason=reason,
                      location=[(Path(f.filename).name, f.name, f.lineno)
                                for f in traceback.extract_tb(error.__traceback__)])
    run.put(receipt, report)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
