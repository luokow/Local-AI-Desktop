using QwenLocalChat.Core;

internal static class RecallDraftTests
{
    public static void PreserveDraftAndSource()
    {
        static void Check(bool value, string label)
        {
            if (!value) throw new InvalidOperationException(label);
        }

        var history = new InputHistoryNavigator();
        var rows = Enumerable.Range(0, 100)
            .Select(i => i % 5 is 0 or 1 ? "相同正文" : $"第 {i} 条\r\n次行")
            .ToArray();
        for (var i = 0; i < rows.Length; ++i) history.Record(rows[i], $"t{i}");
        history.Record("  ");
        var a = history.StartBrowse("\r");
        var b = history.StartBrowse("\r");
        var shown = "甲·尚未保存";
        for (var i = rows.Length - 1; i >= 0; --i)
        {
            shown = a.Browse("甲", shown, true);
            Check(shown == rows[i].ReplaceLineEndings("\r"), $"history order {i}");
            Check(a.PreviewTurnId("甲", shown) == $"t{i}", $"wrong turn for equal text at {i}");
            Check(a.DraftForSave("甲", shown) == "甲·尚未保存", $"preview persisted {i}");
            Check(a.DraftForSave("乙", shown) == shown && a.PreviewTurnId("乙", shown) is null,
                $"crossed owner at {i}");
        }
        var previewB = b.Browse("乙", "乙的草稿", true);
        Check(b.DraftForSave("乙", previewB) == "乙的草稿", "second editor shared a cursor");
        history.Record("新完成的回复", "late");
        Check(b.Browse("乙", previewB, false) == "乙的草稿", "late record displaced draft");
        for (var i = 1; i < rows.Length; ++i)
        {
            shown = a.Browse("甲", shown, false);
            Check(shown == rows[i].ReplaceLineEndings("\r") && a.PreviewTurnId("甲", shown) == $"t{i}",
                $"reverse order {i}");
        }
        Check(a.Browse("甲", shown, false) == "甲·尚未保存", "failed to restore the original draft");
        var fresh = history.StartBrowse("\r");
        var last = fresh.Browse("甲", "", true);
        Check(last == "新完成的回复" && fresh.PreviewTurnId("甲", last) == "late", "fresh browse did not see append");
        Check(fresh.DraftForSave("甲", last) == "", "empty draft replaced");
        Check(fresh.DraftForSave("甲", last + "改") == last + "改", "edit lost while saving");
        Check(fresh.Browse("甲", last + "改", false) == last + "改", "edit lost on Down");
        Check(!fresh.IsPreview("甲", last), "editing did not change ownership");
        history.Clear();
        Check(history.StartBrowse("\r").Browse("乙", "新的对话", true) == "新的对话", "clear did not reset entries");
        history.Record("原样\n保留");
        Check(history.Previous("生图") == "原样\n保留" && history.Next("原样\n保留") == "生图",
            "existing callers must retain raw line endings");
    }
}
