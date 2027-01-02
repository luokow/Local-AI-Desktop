"""A kept source may have an inactive target. Editing just the note must not replace it."""
import argparse
import json
from pathlib import Path
import tempfile

import run
from operations import wait_for_workspace
from window_layout import normal_close


def verify(exe, out, english=False):
    out.mkdir(parents=True, exist_ok=False)
    result = dict(status="FAIL", build=run.sha(exe))
    with tempfile.TemporaryDirectory(prefix="local-ai-terms-", dir=out) as d:
        root = Path(d)
        c = run.Client(exe, root, False, history=True)

        def value(key):
            return c.req("value", key)["value"]

        def rules():
            text = value("HanhuaGlossaryText")
            assert text.splitlines()[0] == "王 = 国王"
            return [json.loads(row[len("#@context "):]) for row in text.splitlines()[1:]]

        def setup(home):
            if english:
                (home / "local-chat/data/ui-language.txt").write_text("en-US", encoding="utf8")

        try:
            c.start(configure=setup)
            wait_for_workspace(c)
            c.resize(1100, 810)
            c.click("HanhuaModeItem")
            c.select("HanhuaSessionPicker", "hanhua-history")
            c.open_hanhua_glossary()
            base = dict(source="Rin", target="凛", speaker="Mio", scene="Map001", note="first", keep=True)
            control = dict(base, speaker="Sora", target="铃", keep=False)
            def check_scopes(first, second, mark):
                c.set_value("HanhuaGlossaryText", "\n".join("#@context " + json.dumps(row)
                                                             for row in (first, second)))
                c.select("HanhuaGlossaryList", "Rin = Rin  [Mio Map001]")
                labels = ("Duplicate", "Conflict", "Check scope") if english else ("重复", "冲突", "核对范围")
                found = [label for label in labels if c.req("contains", label)["contains"]]
                result.setdefault("scopeMarks", []).append(found)
                assert found == ([] if mark is None else [labels[mark]]), (mark, found)
            check_scopes(base, control, None)
            check_scopes(base, dict(base, target="另一备用名"), 0)
            check_scopes(base, dict(base, target="铃", keep=False), 1)
            check_scopes(base, dict(control, speaker=""), 2)
            c.set_value("HanhuaGlossaryText", "王 = 国王\n" + "\n".join("#@context " + json.dumps(row)
                                                            for row in (base, control)))
            assert rules() == [base, control]
            c.select("HanhuaGlossaryList", "Rin = Rin  [Mio Map001]")
            result["loaded"] = value("HanhuaGlossaryTranslation")
            c.set_value("HanhuaContextNote", "changed")
            c.click("HanhuaGlossarySaveEntry")
            result["after_note"] = rules()
            base.update(note="changed")
            assert result["after_note"] == [base, control], result["after_note"]
            c.select("HanhuaGlossaryList", "Rin = Rin  [Mio Map001]")
            assert value("HanhuaGlossaryTranslation") == "凛"
            assert c.req("check", "HanhuaContextKeep")["isChecked"]
            assert not c.req("check", "HanhuaContextKeep", "toggle")["isChecked"]
            c.click("HanhuaGlossarySaveEntry")
            base.update(keep=False)
            assert rules() == [base, control]
            c.select("HanhuaGlossaryList", "Rin = 铃  [Sora Map001]")
            assert value("HanhuaGlossaryTranslation") == "铃"
            c.click("HanhuaGlossaryClose")
            normal_close(c)
            c = run.Client(exe, root, False)
            c.start(preserve_settings=True)
            wait_for_workspace(c)
            c.resize(740, 765)
            c.click("HanhuaModeItem")
            c.select("HanhuaSessionPicker", "hanhua-history")
            c.open_hanhua_glossary()
            result["reopened"] = rules()
            assert result["reopened"] == [base, control]
            c.shot(out / "reopened.png")
            c.click("HanhuaGlossaryClose")
            normal_close(c)
            result["status"] = "PASS"
        finally:
            c.stop()
            run.put(out / "receipt.json", result)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--exe", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--english", action="store_true")
    args = p.parse_args()
    verify(args.exe.resolve(strict=True), args.out.resolve(), args.english)
