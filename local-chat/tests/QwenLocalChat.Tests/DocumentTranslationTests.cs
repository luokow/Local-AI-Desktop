using Markdig;
using System.IO.Compression;
using System.Text;
using System.Xml.Linq;
using QwenLocalChat.Core;

internal static partial class DocumentTranslationTests
{
    static void Check(bool ok, string label)
    {
        if (!ok) throw new InvalidOperationException(label);
    }

    static void Reject(Action action, string label)
    {
        try { action(); }
        catch (Exception e) when (e is InvalidDataException or IOException or UnauthorizedAccessException or ArgumentException) { return; }
        throw new InvalidOperationException("Expected rejection: " + label);
    }

    static readonly XNamespace W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
    const string Styles = """<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:style w:type="paragraph" w:styleId="Title"/></w:styles>""";
    const string Body = """
        <w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t xml:space="preserve"> First </w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>bold</w:t><w:tab/><w:br/><w:t>last</w:t></w:r></w:p>
        <w:p/>
        <w:tbl><w:tblPr><w:tblW w:w="2000" w:type="dxa"/></w:tblPr><w:tblGrid><w:gridCol w:w="1000"/><w:gridCol w:w="1000"/></w:tblGrid>
        <w:tr><w:tc><w:p><w:r><w:t>same</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>same</w:t></w:r></w:p><w:p><w:r><w:t>extra</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
        """;

    static void Word(string path, string body = Body, string? extra = null, string content = "")
    {
        using var zip = ZipFile.Open(path, ZipArchiveMode.Create);
        void Put(string name, string value)
        {
            using var writer = new StreamWriter(zip.CreateEntry(name).Open());
            writer.Write(value);
        }
        Put("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>""");
        Put("_rels/.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>""");
        Put("word/_rels/document.xml.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>""");
        Put("word/document.xml", $"<w:document xmlns:w=\"{W}\"><w:body>{body}</w:body></w:document>");
        Put("word/styles.xml", Styles);
        if (extra != null) Put(extra, content);
    }

    private static void ShortcutReferences(DocumentTranslationStore shelf, string root)
    {
        // Also exercise a saved layout from before single-line captions were editable.
        const string source = "| Left | Right |\n| --- | --- |\n| [Gate] | [Gate] |\n\n[待填] and ![Map] then `[Gate]`\n\nLast sentence.\n\n[Gate]: north.md \"North\"\n[城门]: west.md \"West\"\n[Map]: map.png\n";
        var path = Path.Combine(root, "shortcut.md");
        File.WriteAllText(path, source);
        var bytes = File.ReadAllBytes(path);
        const string legacy = "EDBE51C7F0A55FB68961CC8DCB137B05BE0E2BC24F0B92B8FCF0527B3246E9FB";
        var id = Guid.NewGuid().ToString("N");
        var dir = Directory.CreateDirectory(Path.Combine(root,"data","document-translations",id));
        var info = new DocumentTaskInfo(id, path, Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)),
            legacy, 5, DateTimeOffset.UtcNow, 1);
        var rows = Enumerable.Range(0, 5).Select(i => new DocumentEdit(i)).ToArray();
        rows[4] = new DocumentEdit(4, Draft: "末句手改。", Edited: true, Accepted: true);
        File.WriteAllBytes(Path.Combine(dir.FullName, "source.bin"), bytes);
        File.WriteAllText(Path.Combine(dir.FullName, "task.json"), System.Text.Json.JsonSerializer.Serialize(info));
        File.WriteAllText(Path.Combine(dir.FullName, "state-0.json"),
            System.Text.Json.JsonSerializer.Serialize(new { Id = id, Layout = legacy, First = 0, Rows = rows }));
        var copy = Path.Combine(root, "shortcut-copy.md");
        using (var old = shelf.Open(id))
        {
            Check(old.Parts.Count == 5 && old[4].Accepted && old.Parts[4].Source == "Last sentence.", "shifted legacy edit");
            old.Export(copy);
            Check(File.ReadAllText(copy) == source.Replace("Last sentence.", "末句手改。"), "rebound a prior confirmation");
        }
        using (var fresh = shelf.Import(path))
        {
            Check(fresh.Parts.Select(p=>p.Source).SequenceEqual(["Left","Right","Gate","Gate","and","Map","then","Last sentence."]),
                "editable shortcut or protected token missing");
            fresh.Save(3, "城门", true);
            fresh.Save(5, "路线图", true);
            id = fresh.Info.Id;
        }
        using var current = shelf.Open(id);
        var translated = Path.Combine(root, "shortcut-new.md");
        current.Export(translated);
        Check(File.ReadAllText(translated) == source.Replace("| [Gate] | [Gate] |","| [Gate] | [城门][Gate] |")
            .Replace("![Map]","![路线图][Map]") && File.ReadAllText(path) == source, "changed a shortcut or token outside the selected range");
        Console.WriteLine("Markdown shortcut links and images: prior five positions retained, new labels editable, code and placeholders protected.");
    }

    private static void OldCaptionVariables(DocumentTranslationStore shelf, string root)
    {
        // Fragment order and digest from a real pre-split job. Its accepted
        // link missed the variable. An unaccepted link draft also survives.
        const string source = "[Play @@hero_name@@][] and [Exit %2](exit.md) and ![Post {actor_id}](post.png) and [Coins %1$d](value.md)\n\nLast sentence.\n\n[Play @@hero_name@@]: play.md\n";
        const string layout = "073CD88818D36F755716B2619BA4CA333F32B53A83F2586BAC42AEC57FF912B8";
        var path = Path.Combine(root, "legacy-controls.md");
        File.WriteAllText(path, source);
        var bytes = File.ReadAllBytes(path);
        var id = Guid.NewGuid().ToString("N");
        var dir = Directory.CreateDirectory(Path.Combine(root, "data", "document-translations", id)).FullName;
        var info = new DocumentTaskInfo(id, path, Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)),
            layout, 8, DateTimeOffset.UtcNow, 1);
        var rows = Enumerable.Range(0, 8).Select(i => new DocumentEdit(i)).ToArray();
        rows[0] = new DocumentEdit(0, Draft: "开始", Edited: true, Accepted: true);
        rows[2] = new DocumentEdit(2, Draft: "出口", Edited: true);
        rows[7] = new DocumentEdit(7, Draft: "只改最后一段。", Edited: true, Accepted: true);
        File.WriteAllBytes(Path.Combine(dir, "source.bin"), bytes);
        File.WriteAllText(Path.Combine(dir, "task.json"), System.Text.Json.JsonSerializer.Serialize(info));
        var state = Path.Combine(dir, "state-0.json");
        File.WriteAllText(state, System.Text.Json.JsonSerializer.Serialize(new { Id = id, Layout = layout, First = 0, Rows = rows }));
        var before = File.ReadAllBytes(state);
        using (var old = shelf.Open(id))
        {
            Check(old.Parts[0].Source == "Play @@hero_name@@" && old.Parts[2].Source == "Exit %2" &&
                  rows.Select((r,i) => r == old[i]).All(ok => ok), "changed legacy parts or decisions");
            Check(Enumerable.Range(0, 8).Where(old.NeedsControlReview).SequenceEqual([0]), "missed prior omission");
            var copy = Path.Combine(root, "legacy-before.md");
            old.Export(copy);
            Check(File.ReadAllText(copy).Contains("[开始][Play @@hero_name@@] and [Exit %2](exit.md)"), "prior export changed");
            foreach (var bad in new[] {"出口", "出口 %1", "出口 %2 %2", "出口 %2 @@hero_name@@", "出口 %2\n"})
                Reject(() => old.Save(2, bad, true), "newly accepted missing or changed token");
            Reject(() => old.Save(0, "开始", true), "reaccepted old omission");
            Check(File.ReadAllBytes(state).SequenceEqual(before), "modified old state on read or rejection");
            old.Save(0, "开始 @@hero_name@@", true);
            old.Save(2, "出口 %2", true);
            old.Save(4, "海报 {actor_id}", true);
            old.Save(6, "金币 %1$d", true);
        }
        using var verified = shelf.Open(id);
        Check(!Enumerable.Range(0, 8).Any(verified.NeedsControlReview), "reported a corrected caption");
        Check(verified.Info.Layout == layout && verified[0].Accepted && verified[2].Accepted && verified[7] == rows[7],
              "changed old numbering or unrelated edit");
        var corrected = Path.Combine(root, "legacy-after.md");
        verified.Export(corrected);
        Check(File.ReadAllText(corrected) == source.Replace("[Play @@hero_name@@][]", "[开始 @@hero_name@@][Play @@hero_name@@]")
            .Replace("Post {actor_id}", "海报 {actor_id}").Replace("Coins %1$d", "金币 %1$d")
            .Replace("[Exit %2]", "[出口 %2]").Replace("Last sentence.", rows[7].Draft) &&
            File.ReadAllBytes(path).SequenceEqual(bytes), "lost original variables or changed source");
        Console.WriteLine("Old caption variables: 8 original positions, old confirmation kept, correction accepted only with original tokens.");
    }

    private static void IndexedVariables(DocumentTranslationStore shelf, string root)
    {
        // Both digests come from the same pre-fix writer. Plain text ended
        // the protected span at '$', leaving the width and type on the next part.
        const string md = "[Coins %1$02d](next.md) and [Stars %2$08.2f](stars.md)\n\nLast sentence.\n";
        const string txt = "Coins %1$02d left.\nLast sentence.\n";
        foreach (var (ext, content, count, layout) in new[] {
            ("md", md, 4, "ED5BA0DF2264214A69FAAD0A019A5087053118829E9AE7092A139A5872C21EA2"),
            ("txt", txt, 3, "436A6A887A9392C475AAD991F65C8D0E3189281638EE6016DB663A70B5BA331F") })
        {
            var path = Path.Combine(root, "width." + ext);
            File.WriteAllText(path, content);
            var id = Guid.NewGuid().ToString("N");
            var dir = Directory.CreateDirectory(Path.Combine(root, "data", "document-translations", id)).FullName;
            var hash = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(path)));
            var info = new DocumentTaskInfo(id, path, hash, layout, count, DateTimeOffset.UtcNow, 1);
            var rows = Enumerable.Range(0, count).Select(i => new DocumentEdit(i)).ToArray();
            rows[^1] = new DocumentEdit(count-1, Draft: "旧末句", Edited: true, Accepted: true);
            File.Copy(path, Path.Combine(dir, "source.bin"));
            File.WriteAllText(Path.Combine(dir, "task.json"), System.Text.Json.JsonSerializer.Serialize(info));
            File.WriteAllText(Path.Combine(dir, "state-0.json"), System.Text.Json.JsonSerializer.Serialize(
                new { Id = id, Layout = layout, First = 0, Rows = rows }));
            using (var old = shelf.Open(id))
            {
                if (ext == "md")
                {
                    Reject(() => old.Save(0, "金币 %1$02s", true), "changed conversion");
                    Reject(() => old.Save(2, "星级 %2$08.3f", true), "changed precision");
                    old.Save(0, "金币 %1$02d", true);
                }
                else
                {
                    Reject(() => old.Save(1, "02s 剩余。", true), "changed split conversion");
                    old.Save(1, "02d 剩余。", true);
                }
            }
            using var checkedJob = shelf.Open(id);
            var output = Path.Combine(root, "width-copy." + ext);
            checkedJob.Export(output);
            var expected = (ext == "txt" ? txt.Replace("left.", "剩余。") : md.Replace("Coins", "金币"))
                .Replace("Last sentence.", "旧末句");
            Check(File.ReadAllText(output) == expected && File.ReadAllText(path) == content, "wrong conversion in copy");
            using var fresh = shelf.Import(path);
            Check(fresh.Parts.Select(x => x.Source).SequenceEqual(ext == "txt"
                ? ["Coins", "left.", "Last sentence."] : ["Coins", "and", "Stars", "Last sentence."]), "exposed width");
            var freshId = fresh.Info.Id;
            fresh.Dispose();
            using var opened = shelf.Open(freshId);
            Check(opened.Parts[1].Source == (ext == "txt" ? "left." : "and"), "reparsed a new job with legacy boundaries");
        }
        // The old splitter would exceed the limit before checking the new layout.
        var large = Path.Combine(root, "indexed-many.txt");
        File.WriteAllText(large, string.Concat(Enumerable.Repeat("Left %1$02d\n", 2501)));
        string idMany;
        using (var imported = shelf.Import(large)) idMany = imported.Info.Id;
        using (var resumed = shelf.Open(idMany))
            Check(resumed.Parts.Count == 2501 && resumed.Parts[^1].Source == "Left", "legacy limit on a new job");
        var doc = Path.Combine(root, "two-styles.docx");
        Word(doc, """<w:p><w:r><w:t>Coins %1$</w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>02d left.</w:t></w:r></w:p>""");
        using var word = shelf.Import(doc);
        Check(word.Parts.Select(p => p.Source).SequenceEqual(["Coins", "left."]), "Word conversion spans two styles");
        word.Save(1, "剩余。", true);
        var copy = Path.Combine(root, "two-styles-copy.docx");
        word.Export(copy);
        using var zip = ZipFile.OpenRead(copy);
        using var stream = zip.GetEntry("word/document.xml")!.Open();
        var xml = XDocument.Load(stream);
        Check(xml.Descendants(W + "t").Select(n => n.Value).SequenceEqual(["Coins %1$", "02d 剩余。"]) &&
            xml.Descendants(W + "b").Count() == 1, "Word variable or style changed");
        Console.WriteLine("Indexed format: old MD/TXT layouts retained; type and width protected, DOCX styled runs preserved.");
    }

    private static void ProtectedCaptions(DocumentTranslationStore shelf, string root)
    {
        const string source = """
            [Gate %1] [Gate %1] ![View {name}] [Visit @@who@@][] [Door %2][dir] [Next {id}](east.md)

            [待填] and `[Gate %1]`

            [Gate %1]: north.md
            [门 %1]: west.md
            [View {name}]: map.png
            [Visit @@who@@]: other.md
            [dir]: south.md
            """;
        var file = Path.Combine(root, "caption-controls.md");
        File.WriteAllText(file, source);
        string id;
        using (var job = shelf.Import(file))
        {
            var parts = job.Parts.Select(x => x.Source).ToArray();
            Check(parts.SequenceEqual(["Gate","Gate","View","Visit","Door","Next","and"]),
                "caption controls in editable text: " + string.Join(" | ", parts));
            id = job.Info.Id;
            foreach (var (i, value) in new[] { (1, "门"), (2, "地图"), (3, "会见"), (4, "出口"), (5, "下一处") })
                job.Save(i, value, true);
        }
        using var current = shelf.Open(id);
        var copy = Path.Combine(root, "caption-copy.md");
        current.Export(copy);
        var actual = File.ReadAllText(copy);
        var expected = source.Replace("[Gate %1] [Gate %1]", "[Gate %1] [门 %1][Gate %1]")
            .Replace("![View {name}]", "![地图 {name}][View {name}]")
            .Replace("[Visit @@who@@][]", "[会见 @@who@@][Visit @@who@@]")
            .Replace("[Door %2]", "[出口 %2]").Replace("[Next {id}]", "[下一处 {id}]");
        Check(actual == expected && File.ReadAllText(file) == source, "caption or destination lost: " + actual);
        var rendered = XElement.Parse("<doc>" + Markdown.ToHtml(actual) + "</doc>");
        var links = rendered.Descendants("a").Select(a => (a.Value, (string?)a.Attribute("href")));
        Check(links.SequenceEqual([("Gate %1","north.md"),("门 %1","north.md"),("会见 @@who@@","other.md"),
              ("出口 %2","south.md"),("下一处 {id}","east.md")])
              && (string?)rendered.Descendants("img").Single().Attribute("alt") == "地图 {name}", "caption render: " + actual);
        Console.WriteLine("Markdown captions: variables stayed visible, destinations and image references preserved.");
    }

    private static void RepeatedReferences(DocumentTranslationStore shelf, string root)
    {
        const string source = """
            | One | Two |
            |---|---|
            | [Gate][] | [Gate][] |

            ![Map \[East][] [Gate][other\[]

            [Side
            Gate]

            [Gate]: north.md "North"
            [城门]: west.md "West"
            [Map \[East]: map.png
            [Side Gate]: alley.md
            [other\[]: side.md
            """;
        var path = Path.Combine(root, "routes.md");
        var copy = Path.Combine(root, "routes-copy.md");
        File.WriteAllText(path, source);
        string id;
        using (var job = shelf.Import(path))
        {
            id = job.Info.Id;
            Check(job.Parts.Select(p => p.Source).SequenceEqual(["One","Two","Gate","Gate","Map","East","Gate","Side","Gate"]),
                "route table positions: " + string.Join(" | ", job.Parts.Select(p => p.Source)));
            job.Save(2, "待核", false);
            job.Save(3, "城门", true);
            job.Save(4, "地图", true);
            job.Save(5, "东", true);
            job.Save(6, "侧门", true);
            job.Save(8, "巷口", true);
        }
        using var reopened = shelf.Open(id);
        Check(reopened[2] is { Accepted: false, Draft: "待核" } && reopened[3] is { Accepted: true, Draft: "城门" }, "reopened route edits");
        reopened.Export(copy);
        var pipeline = new MarkdownPipelineBuilder().UsePipeTables().Build();
        var html = Markdown.ToHtml(File.ReadAllText(copy), pipeline);
        var rendered = XElement.Parse("<doc>" + html + "</doc>");
        var links = rendered.Descendants("a").Select(a => (a.Value, (string?)a.Attribute("href"), (string?)a.Attribute("title")));
        Check(links.SequenceEqual([("Gate","north.md","North"), ("城门","north.md","North"), ("侧门","side.md",null), ("Side\n巷口","alley.md",null)]) &&
            rendered.Descendants("td").Select(c => c.Value).SequenceEqual(["Gate","城门"]), "translated table changed route: " + html);
        Check(rendered.Descendants("img").SingleOrDefault() is { } map && (string?)map.Attribute("src") == "map.png" &&
            (string?)map.Attribute("alt") == "地图 [东" && File.ReadAllText(path) == source, "lost image or changed original");
        Console.WriteLine("Reopened Markdown: second Gate translated, both north.md, explicit, image and multiline targets preserved.");
    }

    public static void Run()
    {
        var root = Directory.CreateDirectory(Path.Combine(Environment.CurrentDirectory, "data", "docmt-test-" + Guid.NewGuid().ToString("N")));
        try
        {
            string PathOf(string name) => Path.Combine(root.FullName, name);
            var source = PathOf("original.docx");
            Word(source);
            var original = File.ReadAllBytes(source);
            var shelf = new DocumentTranslationStore(root.FullName);
            string id;
            using (var job = shelf.Import(source))
            {
                id = job.Info.Id;
                Check(job.Parts.Select(p => p.Source).SequenceEqual(["First", "bold", "last", "same", "same", "extra"]), "coverage or position");
                Check(job.Parts[3].Cell == 1 && job.Parts[4].Cell == 2 && job.Parts[5].Paragraph == 5, "same cell text / second paragraph");
                job.Save(1, "粗体", accept: true);
                job.Save(3, "待定", accept: false);
                job.Save(4, "第二格", accept: true);
                Reject(() => shelf.Open(id), "task already open");
                Reject(() => job.Export(source), "overwriting original");
                File.WriteAllText(PathOf("exists.docx"), "old");
                Reject(() => job.Export(PathOf("exists.docx")), "overwriting another file");
                Check(File.ReadAllText(PathOf("exists.docx")) == "old", "destination was overwritten");
                Reject(() => job.Save(1, "改\n行", true), "control");
            }
            using (var reopened = shelf.Open(id))
            {
                Check(reopened[3].Draft == "待定" && !reopened[3].Accepted, "draft survives close");
                reopened.Export(PathOf("saved.docx"));
                using var output = ZipFile.OpenRead(PathOf("saved.docx"));
                using var doc = output.GetEntry("word/document.xml")!.Open();
                using var style = new StreamReader(output.GetEntry("word/styles.xml")!.Open());
                var xml = XDocument.Load(doc, LoadOptions.PreserveWhitespace);
                var expected = Body.Replace(">bold<", ">粗体<").Replace(">same</w:t></w:r></w:p><w:p>", ">第二格</w:t></w:r></w:p><w:p>");
                Check(XNode.DeepEquals(xml, XDocument.Parse($"<w:document xmlns:w=\"{W}\"><w:body>{expected}</w:body></w:document>", LoadOptions.PreserveWhitespace)), "DOCX run style, break, tab, cell, blank paragraph, draft or text changed");
                Check(style.ReadToEnd() == Styles && File.ReadAllBytes(source).SequenceEqual(original), "styles or original changed");
                Console.WriteLine("DOCX 6/6 fragments, 2 accepted, 1 draft omitted. Original bytes, properties, tab, break and two same cells verified.");
            }
            foreach (var bad in new[] { "word/vbaProject.bin", "word/embeddings/a.bin", "../file", "WORD/Document.xml", "word/_rels/footer1.xml.rels" })
            {
                var path = PathOf(Guid.NewGuid() + ".docx");
                Word(path, extra: bad, content: """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="https://example.invalid/" TargetMode="External" Id="r1" Type="hyperlink"/></Relationships>""");
                Reject(() => shelf.Import(path), bad);
            }
            Check(shelf.List().Single().Id == id, "unsafe imports left tasks");
            var filename = PathOf("guide.md");
            const string md = "---\ntitle: meta\n---\n# Sword **red**\r\n\nUse `attack` [here](https://example.invalid/a).\n\n~~~txt\nCODE\n~~~\n\n| A | B |\n|---|---|\n| East | West |\n";
            File.WriteAllText(filename, md, new UTF8Encoding(true));
            using (var note = shelf.Import(filename))
            {
                var sources = note.Parts.Select(p => p.Source).ToArray();
                Check(sources.SequenceEqual(["Sword","red","Use","here","A","B","East","West"]), "Markdown slots: " + string.Join("/", sources));
                note.Save(0, "剑", true);
                note.Save(1, "红色", true);
                note.Save(3, "这里", true);
                note.Save(7, "西", true);
                note.Export(PathOf("out.md"));
                var expected = md.Replace("Sword **red**", "剑 **红色**").Replace("[here]", "[这里]").Replace("West", "西");
                Check(File.ReadAllBytes(PathOf("out.md")).SequenceEqual(Encoding.UTF8.GetPreamble().Concat(Encoding.UTF8.GetBytes(expected))),
                    "Markdown formatting or BOM");
            }
            const string txt = "  前\\V[7]後 %1 {{name}}\r\n\r\n\tText  \n";
            var utf16 = new UnicodeEncoding(true, true, true);
            File.WriteAllText(PathOf("note.txt"), txt, utf16);
            using (var note = shelf.Import(PathOf("note.txt")))
            {
                Check(note.Parts.Select(p => p.Source).SequenceEqual(["前","後","Text"]), "TXT locked tokens");
                Reject(() => note.Save(0, "我%1", true), "extra variable");
                note.Save(1, "后", true);
                note.Export(PathOf("out.txt"));
                Check(File.ReadAllBytes(PathOf("out.txt")).SequenceEqual(utf16.GetPreamble().Concat(utf16.GetBytes(txt.Replace("後","后")))), "TXT format");
            }
            File.WriteAllBytes(PathOf("bad.txt"), [0xff, 0xfe, 1]);
            Reject(() => shelf.Import(PathOf("bad.txt")), "invalid byte sequence");
            Console.WriteLine("Markdown 8/8 fragments and UTF-16 BE text 3/3. BOM, mixed endings, code, link, table and controls checked.");
            const string controls = @"前\V[7]Hero%1, \*escaped\* [the link](path) {name} [color=#fff]abc[/color]";
            File.WriteAllText(PathOf("escapes.md"), controls);
            using (var escapes = shelf.Import(PathOf("escapes.md")))
            {
                var slots = escapes.Parts.Select(p => p.Source).ToArray();
                Check(slots.SequenceEqual(["前", "Hero", "escaped", "the link", "abc"]), "markdown escape spans " + string.Join("/", slots));
                escapes.Save(1, "勇者", true);
                escapes.Save(2, "标记", true);
                escapes.Save(4, "你好", true);
                escapes.Export(PathOf("escapes-out.md"));
                Check(File.ReadAllText(PathOf("escapes-out.md")) == @"前\V[7]勇者%1, \*标记\* [the link](path) {name} [color=#fff]你好[/color]", "markdown controls moved");
            }
            var safe = PathOf("tokens.docx");
            Word(safe, """<w:p><w:r><w:t>hero\V</w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>[8]blue</w:t></w:r></w:p>""");
            string tokenId;
            using (var job = shelf.Import(safe))
            {
                tokenId = job.Info.Id;
                Check(job.Parts.Select(p => p.Source).SequenceEqual(["hero","blue"]), "cross-style controls");
                job.Save(0,"手改",true,true);
                job.Save(1,"蓝色",true);
                job.Export(PathOf("tokens-out.docx"));
                using var zip = ZipFile.OpenRead(PathOf("tokens-out.docx"));
                using var part = zip.GetEntry("word/document.xml")!.Open();
                Check(XDocument.Load(part).Descendants(W+"t").Select(t => t.Value).SequenceEqual([@"hero\V","[8]蓝色"]), "control or draft changed");
            }
            using (var job = shelf.Open(tokenId))
                Check(job[0] is { KeepOriginal:true, Draft:"手改", Eligible:false }, "lost manual text when keeping original");
            var state = PathOf(Path.Combine("data","document-translations",tokenId,"state-0.json"));
            var saved = File.ReadAllText(state);
            File.WriteAllText(state, saved.Replace("\"Position\":1", "\"Position\":0"));
            Reject(() => shelf.Open(tokenId), "duplicate position");
            File.Move(state,state+".missing");
            Reject(() => shelf.Open(tokenId), "missing progress");
            File.WriteAllText(state,saved);
            File.WriteAllText(Path.Combine(Path.GetDirectoryName(state)!,"source.bin"),"different");
            Reject(() => shelf.Open(tokenId), "changed snapshot");
            RepeatedReferences(shelf, root.FullName);
            ShortcutReferences(shelf, root.FullName);
            OldCaptionVariables(shelf, root.FullName);
            IndexedVariables(shelf, root.FullName);
            ProtectedCaptions(shelf, root.FullName);
            Console.WriteLine("Cross-run controls, Markdown escapes, keep-original lock, duplicate/missing progress and changed snapshot checked.");
        }
        finally { root.Delete(true); }
    }
}
