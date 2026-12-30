"""Exercise the native settings pickers and their optional manual paths on a private desktop."""
import argparse
import copy
from pathlib import Path
import tempfile
import time

import run
from operations import wait_for_workspace

FIELDS = (
    ("Text", "TextModelPath", "ModelPathSetting", ".gguf"),
    ("Hanhua", "HanhuaPackRoot", "HanhuaPackRootSetting", ""),
    ("Hanhua", "HanhuaPythonExe", "HanhuaPythonExeSetting", ".exe"),
    ("Hanhua", "HanhuaMitRoot", "HanhuaMitRootSetting", ""),
    ("Hanhua", "HanhuaFillModel", "HanhuaFillModelPathSetting", ".gguf"),
    ("Hanhua", "HanhuaCloudConfig", "HanhuaCloudConfigSetting", ".json"),
)


def select_file(client, path):
    path = run.check_open_file(path)
    gui = run.gui
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        time.sleep(.12)
        for window in client.desk.EnumDesktopWindows():
            if gui.GetClassName(window) != "#32770" or not gui.IsWindowVisible(window):
                continue
            edits = []
            gui.EnumChildWindows(window, lambda hwnd, _: edits.append(hwnd)
                                 if gui.GetClassName(hwnd) == "Edit" and gui.IsWindowVisible(hwnd) else None, None)
            target = next((e for e in edits if gui.GetClassName(gui.GetParent(e)) in ('ComboBox','ComboBoxEx32')), None)
            if not target:
                continue
            run._type_save_path(window, target, path)
            time.sleep(.22)
            if run._picker_text(target) != str(path):
                continue
            run.check_open_file(path)
            gui.PostMessage(gui.GetDlgItem(window, 1), run.con.BM_CLICK, 0, 0)
            return "selected"
    raise AssertionError("The file picker did not accept the requested filename")


def model_files(root):
    """File indicators use the project root even when launched outside it."""
    path = root / "runtime/model-profiles.json"
    catalog = run.get(path)
    relative, absolute = catalog["profiles"]
    assert Path(absolute["service"]["model_path"]).is_file()
    rel = Path("models") / "本地 样例" / "current.gguf"
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).touch()
    relative["service"]["model_path"] = str(rel)
    missing = copy.deepcopy(relative)
    missing.update(id="missing-path", display_name="Missing file")
    missing["service"].update(model_path=str(rel.with_name("missing.gguf")), port=19137)
    catalog["profiles"].append(missing)
    run.put(path, catalog)


def check_card_paths(client, report):
    names = ("qwen-local", "sakura-galtransl-7b-v3-7", "missing-path")
    statuses = {key: client.info("TextModelProfileCard_" + key)["accessibleName"].split("，")[-1]
                for key in names}
    report["modelFileStates"] = statuses
    assert statuses == {names[0]: "本地文件可用", names[1]: "本地文件可用",
                        names[2]: "配置路径待检查"}, statuses
    assert r"models\本地 样例\current.gguf" in client.info("TextModelPathPickButton")["accessibleName"]


def check(client, out, report):
    choices = {}
    client.start(model_files)
    wait_for_workspace(client)
    client.resize('maximize', 0)
    client.click("SettingsButton")
    for section in ("Text", "Hanhua"):
        client.click(section + "SettingsSectionItem")
        time.sleep(.25)
        fields = [field for field in FIELDS if field[0] == section]
        bounds = client.req("rects")["bounds"]
        for _, prefix, field, suffix in fields:
            if prefix + "PickButton" not in bounds or field in bounds:
                report["errors"].append(field + ": expected a picker instead of a default text editor")
        if section == "Text":
            assert "ModelAliasSetting" in bounds, "Model alias should remain editable"
            check_card_paths(client, report)
        if report["errors"]:
            continue
        for _, prefix, field, suffix in fields:
            pick, edit = prefix + "PickButton", prefix + "EditButton"
            assert client.info(pick)["control"] == "Button" and client.info(edit)["isTabStop"]
            adjacent = {p + "PickButton": client.info(p + "PickButton")["accessibleName"]
                        for _, p, _, _ in fields if p != prefix}
            client.focus(pick)
            if prefix in ("TextModelPath", "HanhuaPackRoot"):
                time.sleep(.3)
                client.shot(out / (section + ".png"))
            client.click(edit)
            assert client.info(field)["control"] == "TextBox"
            draft = "models\\relative" + suffix
            client.set_value(field, draft)
            run.wait_value(client, field, draft)
            client.click(edit)
            assert draft in client.info(pick)["accessibleName"]
            if prefix == "TextModelPath":
                draft_card = client.info("TextModelProfileCard_qwen-local")["accessibleName"]
                assert "路径待保存" in draft_card, draft_card
                report["draftStatus"] = draft_card
                assert "配置路径待检查" in client.info("TextModelProfileCard_missing-path")["accessibleName"]
            choose = run.drive_native_file_picker if suffix else run.drive_native_folder_picker
            client.click(pick)
            assert choose(client) == "cancelled"
            time.sleep(.23)
            client.click(edit)
            run.wait_value(client, field, draft)
            client.click(edit)
            chosen = client.dir / ("选择 样例 " + prefix + suffix)
            if suffix:
                chosen.touch()
            else:
                chosen.mkdir()
            client.click(pick)
            time.sleep(.55)
            assert (select_file if suffix else choose)(client, chosen) == "selected"
            deadline = time.monotonic() + 6
            while str(chosen) not in client.info(pick)["accessibleName"]:
                if time.monotonic() >= deadline:
                    raise AssertionError((pick, chosen, client.info(pick)["accessibleName"]))
                time.sleep(.1)
            client.click(edit)
            run.wait_value(client, field, str(chosen))
            client.click(edit)
            for key, original in adjacent.items():
                assert client.info(key)["accessibleName"] == original, (pick, key)
            choices[field] = str(chosen)
            report["checked"].append(field)
        client.resize('restore', 0)
        client.resize(500, 720, allow_offscreen=True)
        bounds = client.req("rects")["bounds"]
        view = bounds["SettingsContentScrollViewer"]
        for _, prefix, field, suffix in fields:
            a,b = (bounds[prefix + key + 'Button'] for key in ('Pick','Edit'))
            assert a['x'] >= view['x'] - 1 and a["w"] > 80 and a["x"]+a["w"] <= b["x"]+1 and b["x"]+b["w"] <= view["x"]+view["w"]+1
        client.resize('maximize', 0)
    if not report["errors"]:
        assert len(report["checked"]) == len(FIELDS)
        client.click("HeaderSaveSettingsButton")
        deadline = time.monotonic() + 10
        while "CloseSettingsButton" in client.req("rects")["bounds"]:
            if time.monotonic() >= deadline:
                client.shot(out / "save-failure.png")
                raise AssertionError("Saving the selected paths did not return to the workspace")
            time.sleep(.1)
        # The probe seeds new runtime profiles by default. Relaunch with this
        # fixture's saved profiles so the default seed cannot overwrite them.
        client.stop()
        runtime = client.dir / "runtime"
        saved = {file.name: file.read_bytes() for file in runtime.glob("*.json")}

        def preserve_profiles(directory):
            for name, data in saved.items():
                (directory / "runtime" / name).write_bytes(data)

        reopened = run.Client(client.exe, client.dir, False)
        try:
            reopened.start(preserve_profiles, preserve_settings=True)
            wait_for_workspace(reopened)
            reopened.click("SettingsButton")
            for section in ("Text", "Hanhua"):
                reopened.click(section + "SettingsSectionItem")
                if section == "Text":
                    saved_card = reopened.info("TextModelProfileCard_qwen-local")["accessibleName"]
                    assert "本地文件可用" in saved_card, saved_card
                    report["reopenedStatus"] = saved_card
                for area, prefix, field, _ in FIELDS:
                    if area != section:
                        continue
                    assert choices[field] in reopened.info(prefix + "PickButton")["accessibleName"], field
                    reopened.click(prefix + "EditButton")
                    run.wait_value(reopened, field, choices[field])
                    reopened.click(prefix + "EditButton")
                    report["reopened"].append(field)
        finally:
            reopened.stop()
        report["status"] = "PASS"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    result = dict(status="FAIL", errors=[], checked=[], reopened=[], sha=run.sha(args.exe))
    with tempfile.TemporaryDirectory(dir=args.out, ignore_cleanup_errors=True) as folder:
        client = run.Client(args.exe, Path(folder), False, history=True)
        try:
            check(client, args.out, result)
        finally:
            if client.process is not None:
                client.stop()
            run.put(args.out/"receipt.json", result)
    if result["errors"]:
        raise AssertionError(result["errors"])
