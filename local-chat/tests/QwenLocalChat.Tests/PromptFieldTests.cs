using QwenLocalChat.Core;

internal static class PromptFieldTests
{
    private static void Require(bool value, string reason)
    {
        if (!value) throw new InvalidOperationException(reason);
    }

    public static void Run()
    {
        var shortcut = new StarterModule("custom-image", "只换背景", "人物小舟，半身居中，背景{{@背景|textarea:required}}。");
        var template = new PromptTemplate(shortcut.Prompt);
        var filled = template.Fill(new Dictionary<PromptField, string>
        {
            [new("背景", PromptValueKind.Multiline, true)] = "雪林"
        });
        Require(filled == "人物小舟，半身居中，背景雪林。", "Only the selected background should change to 雪林.");

        var actual = ChatDraftDiff.Between("人物小舟，半身居中，背景港口。", filled);
        Require(actual.Count == 1 && actual[0].Before == "港口" && actual[0].After == "雪林", "background diff");
        var longValue = " $1\\n & \"#{}\" {{@名字|text}} 🎥\r\n" + new string('景', 24000) + "\n尾 ";
        var repeated = new PromptTemplate("{pic} {id} {{name}} {{CLIPBOARD}} {{@景|textarea}}\n{{@景|textarea}} {{@名字|text}}");
        Require(repeated.Fields.Count == 2 && repeated.Fill(new Dictionary<PromptField, string>
        {
            [repeated.Fields[0]] = longValue, [repeated.Fields[1]] = "甲"
        }) == "{pic} {id} {{name}} {{CLIPBOARD}} " + longValue + "\n" + longValue + " 甲", "literal substitution");
        Require(new PromptTemplate("{pic} {id} {{name}}").Fill(new Dictionary<PromptField, string>()) == "{pic} {id} {{name}}",
            "old custom prompt changed");
        Require(new PromptTemplate("选填{{@景|textarea}}").Fill(new Dictionary<PromptField, string>()) == "选填", "optional");
        Reject(PromptFieldError.Missing, () => template.Fill(new Dictionary<PromptField, string>()));
        Reject(PromptFieldError.Missing, () => template.Fill(new Dictionary<PromptField, string> { [template.Fields[0]] = " \n" }));
        Reject(PromptFieldError.Marker, () => new PromptTemplate("{{@未闭合|number"));
        Reject(PromptFieldError.Conflict, () => new PromptTemplate("{{@景|text}}{{@景|textarea}}"));
        Reject(PromptFieldError.Conflict, () => new PromptTemplate("{{@景|text:required}}{{@景|text}}"));
        Reject(PromptFieldError.SingleLine, () => new PromptTemplate("{{@景|text}}").Fill(
            new Dictionary<PromptField, string> { [new("景", PromptValueKind.Text, false)] = "甲\n乙" }));
        var count = new PromptTemplate("{{@时长|number:required}} 秒");
        string Seconds(string input) => count.Fill(new Dictionary<PromptField, string> { [count.Fields.Single()] = input });
        Require(Seconds("03.50") == "03.50 秒", "must not reformat an author's number");
        foreach (var bad in new[] { "1,2", "NaN", "3秒", "1e900", "Infinity" })
            Reject(PromptFieldError.Number, () => Seconds(bad));

        GuardedDrafts();
        Revisions();
    }

    private static void Reject(PromptFieldError error, Action attempt)
    {
        try { attempt(); }
        catch (PromptFieldException ex) when (ex.Error == error) { return; }
        throw new InvalidOperationException("Should reject " + error);
    }

    private static void GuardedDrafts()
    {
        var history = new PromptDraftHistory();
        foreach (var area in Enum.GetValues<StarterWorkspace>())
        {
            var first = new PromptDraft(area, "A", "input", "手改甲稿和 {id} 原句");
            var other = first with { SessionId = "B" };
            var hand = first with { Text = "刚刚手改" };
            var field = new PromptField("背景", PromptValueKind.Multiline, true);
            var values = new Dictionary<PromptField, string> { [field] = "渡口" };
            var edit = PromptFill.Preview(first, "背景" + field.Marker, values, first.Text + "\n");
            Require(edit.After.Text == "手改甲稿和 {id} 原句\n背景渡口", "append lost manual text");
            Require(history.Last(first) is null, "preview or cancel must not create an applied edit");
            int writes = 0;
            bool Accept(string body) { writes++; return body == edit.After.Text; }
            foreach (var stale in new[] { other, hand, first with { Target = "slot" }, first with { Context = "B" },
                first with { Workspace = area == StarterWorkspace.Image ? StarterWorkspace.Chat : StarterWorkspace.Image } })
                Require(!history.Apply(edit, stale, Accept), "stale destination");
            Require(writes == 0 && !history.Apply(edit, first, _ => false) && history.Last(edit.After) is null, "refused write");
            Require(history.Apply(edit, first, Accept) && writes == 1, "accepted write");
            Require(history.Last(edit.After with { SessionId = "B" }) is null &&
                    history.Last(edit.After with { Text = "作者手改" }) is null, "cross-draft refill");
            Require(!history.Undo(edit, hand, Accept) && writes == 1, "undo after manual edit");
            Require(!history.Undo(edit, edit.After, _ => false), "failed undo reported success");
            var same = history.Last(edit.After);
            Require(same != null && same.Values[field] == "渡口" && same.Prefix == first.Text + "\n", "return to draft");
            var second = PromptFill.Preview(edit.After, edit.Template, new Dictionary<PromptField, string> { [field] = "雪林" }, edit.Prefix);
            Require(history.Apply(second, edit.After, s => s == "手改甲稿和 {id} 原句\n背景雪林"), "refill appended twice");
            Require(!history.Undo(edit, edit.After, _ => true), "stale undo");
            Require(history.Undo(second, second.After, text => text == "手改甲稿和 {id} 原句\n背景渡口"), "undo exact draft");
            Require(history.Last(second.After) is null, "undo not consumed");
        }
    }

    private static void Revisions()
    {
        var root = Directory.CreateTempSubdirectory("prompt-fields-");
        try
        {
            var path = root.FullName;
            var originals = new StarterModuleStore(path, StarterWorkspace.Image);
            var old = originals.Save(null, "同名", "旧 {pic} {{背景}}");
            var saved = File.ReadAllBytes(Path.Combine(path, "image-starter-modules.json"));
            var library = new PromptRevisionStore(path, StarterWorkspace.Image);
            var first = library.Save("同名", "构图不变\n{{@背景|textarea:required}}");
            var second = library.Save("同名", "构图不变，人物不变\n{{@背景|textarea:required}}");
            Require(first.Version == 1 && second.Version == 2 && first.Id != second.Id, "must not overwrite version 1");
            var reopened = new PromptRevisionStore(path, StarterWorkspace.Image).Load();
            Require(reopened.SequenceEqual(new[] { second, first }), "reopened revisions changed");
            var chat = new PromptRevisionStore(path, StarterWorkspace.Chat);
            Require(chat.Load().Count == 0 && chat.Save("同名", "聊天{{@背景|number}}").Version == 1, "same-name scopes");
            Require(originals.Load(out _).Contains(old) && saved.SequenceEqual(File.ReadAllBytes(Path.Combine(path,
                "image-starter-modules.json"))), "old shortcut overwritten");
            var file = Path.Combine(path, "image-prompt-revisions.json");
            File.WriteAllText(file, "[{");
            try { library.Save("同名", "new"); throw new InvalidOperationException("damaged library overwritten"); }
            catch (IOException) { Require(File.ReadAllText(file) == "[{", "damaged file changed"); }
        }
        finally { root.Delete(true); }
    }
}
