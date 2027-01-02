using System.Text.Json;
using QwenLocalChat.Core;

internal static class HanhuaToolChoiceTests
{
    private const string Scoped = "#@context {\"source\":\"王\",\"target\":\"船长\",\"speaker\":\"Rin\",\"note\":\"LOCAL-ONLY\"}";
    private const string Ordinary = "船 = 渡船";
    private const string Both = Ordinary + "\r\n  " + Scoped;

    public static void KeepsToolAndWorkRootsSeparate()
    {
        var temp = Directory.CreateTempSubdirectory("independent-hanhua-");
        try
        {
            var root = Directory.CreateDirectory(Path.Combine(temp.FullName, "自选版")).FullName;
            var tools = Directory.CreateDirectory(Path.Combine(root, "tools")).FullName;
            var customWorker = Path.Combine(tools, "one_click_rm.py");
            File.WriteAllText(customWorker, "# independent");
            var prefs = Path.Combine(temp.FullName, "settings.json");
            var old = new LocalChatSettings { HanhuaPackRoot = root, HanhuaPythonExe = Path.Combine(temp.FullName, "python.exe") };
            var data = JsonSerializer.SerializeToNode(old)!.AsObject();
            data.Remove("hanhua_use_bundled_editors");
            File.WriteAllText(prefs, data.ToJsonString());
            var store = new SettingsStore(prefs);
            var original = store.Load().Settings;
            var game = Path.Combine(temp.FullName, "故事");
            var copy = Path.Combine(root, "故事-简中");
            var album = Path.Combine(temp.FullName, "历史", "第二册");
            var bundled = Path.Combine(AppContext.BaseDirectory, "Resources", "hanhua");
            var apiRoot = Path.Combine(temp.FullName, "managed");
            HanhuaLaunch Local(LocalChatSettings s) =>
                HanhuaCommand.Game(s, HanhuaEngine.LocalQwen, game, "private", 19191, Both);
            void Launch(HanhuaLaunch l, string from, string script, bool redirect = false)
            {
                var args = l.Arguments.ToList();
                var index = args.IndexOf("--output-root");
                if (args[1] != Path.Combine(from, "tools", script)
                    || l.WorkingDirectory != root || l.FileName != old.HanhuaPythonExe
                    || (index >= 0) != redirect || redirect && args[index + 1] != root)
                    throw new InvalidOperationException($"Wrong tool or data folder for {script} ({Path.GetFileName(from)}).");
            }
            Launch(Local(original), root, "one_click_rm.py");
            data["hanhua_use_bundled_editors"] = true;
            File.WriteAllText(prefs, data.ToJsonString());
            var chosen = store.Load().Settings;
            store.Save(chosen);
            var current = store.Load().Settings;
            var rpg = Local(current);
            Launch(rpg, bundled, "one_click_rm.py", true);
            if (!current.HanhuaFieldsChanged(original) || current.HanhuaPackRoot != original.HanhuaPackRoot
                || rpg.Environment[HanhuaCommand.LocalPortEnv] != "19191" || rpg.Environment[HanhuaCommand.GlossaryEnv] != Both
                || rpg.Environment["PYTHONDONTWRITEBYTECODE"] != "1")
                throw new InvalidOperationException("The local choice must survive save and retain the selected profile and terms.");
            var review = HanhuaCommand.ReviewGame(current, HanhuaEngine.LocalQwen, copy, "private", 19191, Both);
            Launch(review, bundled, "rm_text_review.py");
            if (!review.Arguments.Contains(copy) || !review.Arguments.Contains(Path.Combine(root, "work", Path.GetFileName(copy)))
                || !review.Environment[HanhuaCommand.GlossaryEnv].Contains("LOCAL-ONLY"))
                throw new InvalidOperationException("RPG review lost its working copy or local terms.");
            var image = HanhuaCommand.ReviewImage(current, album, null, focusPage: "page2", focusId: "balloon4");
            Launch(image, bundled, "image_text_review.py");
            Launch(HanhuaCommand.ReviewImageLocations(current, album), bundled, "image_text_review.py");
            if (!image.Arguments.Contains(album) || !image.Arguments.Contains("balloon4"))
                throw new InvalidOperationException("Image review must reopen the same imported album and selection.");
            Launch(HanhuaCommand.ImageOcr(current, album, album), bundled, "ocr_extract_local.py");
            Launch(HanhuaCommand.ImageOcrCatchUp(current, album, album), bundled, "ocr_extract_local.py");
            Launch(HanhuaCommand.ImageTypeset(current, album), bundled, "typeset_ocr_local.py");
            Launch(HanhuaCommand.ImageTypesetCatchUp(current, album), bundled, "typeset_ocr_local.py");
            Launch(HanhuaCommand.ImageFill(current, HanhuaEngine.LocalQwen, album), bundled, "fill_ocr_local.py");
            Launch(HanhuaCommand.ImageFillCatchUp(current, HanhuaEngine.LocalQwen, album), bundled, "fill_ocr_local.py");
            Launch(HanhuaCommand.UnityPlay(current, HanhuaEngine.LocalQwen, game), bundled, "one_click_unity.py");
            Launch(HanhuaCommand.UnityPrefill(current, HanhuaEngine.LocalQwen, game), bundled, "one_click_unity.py");
            Launch(HanhuaCommand.UnityManagement(current, "--inspect", game), bundled, "unity_manage.py");
            Launch(HanhuaCommand.ElectronInspect(current, game), bundled, "one_click_electron.py");
            Launch(HanhuaCommand.Electron(current, HanhuaEngine.LocalQwen, game, null, null, Both), bundled, "one_click_electron.py");
            Launch(HanhuaCommand.ReviewScreenshot(current, Both), bundled, "vision_window.py");
            var story = HanhuaCommand.ReviewStory(current, new("renpy", game, copy), Both);
            Launch(story, bundled, "story_external.py");
            var withMit = current with { HanhuaMitRoot = Path.Combine(root, "自选识字") };
            var dialogue = HanhuaCommand.ReviewStory(withMit, new("unity", game, copy), Both);
            var screenshot = HanhuaCommand.ReviewScreenshot(withMit, Both);
            foreach (var entry in new[] { screenshot, dialogue })
                if (!entry.Environment.TryGetValue("HANHUA_MIT_ROOT", out var mit) || mit != withMit.HanhuaMitRoot)
                    throw new InvalidOperationException("Screenshot review lost its OCR environment in " + entry.Arguments[1]);
            Launch(HanhuaCommand.Game(current, HanhuaEngine.Aliyun, game), bundled, "one_click_rm.py", true);
            Launch(HanhuaCommand.ReviewGame(current, HanhuaEngine.Aliyun, copy, null, null, Both), bundled, "rm_text_review.py");
            Launch(HanhuaCommand.UnityPlay(original, HanhuaEngine.LocalQwen, game), root, "one_click_unity.py");
            Launch(HanhuaCommand.ImageTypeset(original, album), root, "typeset_ocr_local.py");
            var overridePath = Environment.GetEnvironmentVariable(HanhuaCommand.WorkRootEnv);
            var work = string.IsNullOrWhiteSpace(overridePath) ? Path.Combine(root, "work") : Path.GetFullPath(overridePath);
            if (story.Environment[HanhuaCommand.WorkRootEnv] != work || story.Environment["HANHUA_PACK_ROOT"] != root
                || rpg.Environment["HANHUA_PACK_ROOT"] != root || image.Environment["HANHUA_PACK_ROOT"] != root
                || story.Environment["PYTHONDONTWRITEBYTECODE"] != "1")
                throw new InvalidOperationException("Bundled tools lost their external settings or writable work root.");
            var paid = current with { HanhuaApiPack = apiRoot, HanhuaApiScope = "selection" };
            Launch(HanhuaCommand.Game(paid, HanhuaEngine.Aliyun, game), apiRoot, "one_click_rm.py", true);
            Launch(HanhuaCommand.ReviewGame(paid, HanhuaEngine.Aliyun, copy, null, null, Both), apiRoot, "rm_text_review.py");
            Directory.CreateDirectory(Path.Combine(apiRoot, "tools"));
            File.WriteAllText(Path.Combine(apiRoot, "tools", "one_click_game_text.py"), "# inspect");
            Launch(HanhuaCommand.TextInspect(paid, game), apiRoot, "one_click_game_text.py");
            var cloudImage = HanhuaCommand.ImageOcr(paid, album, album);
            Launch(cloudImage, apiRoot, "ocr_extract_local.py");
            if (cloudImage.Environment["HANHUA_PACK_ROOT"] != root)
                throw new InvalidOperationException("The API tool pack must not replace local dictionaries.");
            store.Save(original);
            Launch(Local(store.Load().Settings), root, "one_click_rm.py");
            if (File.ReadAllText(customWorker) != "# independent" || Directory.EnumerateFiles(tools).Count() != 1)
                throw new InvalidOperationException("Selecting another tool must not install into the chosen directory.");

            var imageOnly = Directory.CreateDirectory(Path.Combine(temp.FullName, "只有图片")).FullName;
            Directory.CreateDirectory(Path.Combine(imageOnly, "tools"));
            File.WriteAllText(old.HanhuaPythonExe, "# fixture");
            foreach (var script in new[] { "ocr_extract_local.py", "typeset_ocr_local.py", "fill_ocr_local.py" })
                File.WriteAllText(Path.Combine(imageOnly, "tools", script), "# fixture");
            var page = original with { HanhuaPackRoot = imageOnly, HanhuaMitRoot = imageOnly };
            if (HanhuaCommand.Validate(page, HanhuaKind.Image) != null || HanhuaCommand.Validate(page, HanhuaKind.Game) == null)
                throw new InvalidOperationException("Image-only toolkits should require only the image pipeline.");
            var inherited = Environment.GetEnvironmentVariable("HANHUA_PACK_ROOT");
            try
            {
                Environment.SetEnvironmentVariable("HANHUA_PACK_ROOT", "unrelated");
                var separate = HanhuaProcessHost.CreateStartInfo(HanhuaCommand.ImageOcr(page, album, album));
                var shared = HanhuaProcessHost.CreateStartInfo(story);
                if (separate.Environment.ContainsKey("HANHUA_PACK_ROOT") || shared.Environment["HANHUA_PACK_ROOT"] != root)
                    throw new InvalidOperationException("An unrelated parent process must not override the chosen tool root.");
            }
            finally { Environment.SetEnvironmentVariable("HANHUA_PACK_ROOT", inherited); }
        }
        finally { RemoveFixture(temp); }
    }

    public static void SharesScopedTermsWithLocalRpgOnly()
    {
        var root = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N"));
        var s = new LocalChatSettings { HanhuaPackRoot = root, HanhuaPythonExe = Path.Combine(root, "python.exe") };
        var paid = s with { HanhuaApiPack = Path.Combine(root, "api") };
        var denied = new[] {
            HanhuaCommand.Game(s, HanhuaEngine.Aliyun, root, glossary: Both),
            HanhuaCommand.Game(paid, HanhuaEngine.Aliyun, root, glossary: Both),
            HanhuaCommand.ReviewGame(paid, HanhuaEngine.Aliyun, root, null, null, Both),
            HanhuaCommand.ImageFill(s, HanhuaEngine.Aliyun, root, glossary: Both),
            HanhuaCommand.ImageFillCatchUp(s, HanhuaEngine.LocalQwen, root, glossary: Both),
            HanhuaCommand.ReviewImage(s, root, null, glossary: Both),
            HanhuaCommand.ReviewScreenshot(s, Both),
            HanhuaCommand.UnityPlay(s, HanhuaEngine.LocalQwen, root, glossary: Both),
        };
        foreach (var l in denied)
            if (l.Environment[HanhuaCommand.GlossaryEnv] != Ordinary)
                throw new InvalidOperationException("A local RPG note reached an unrelated script: " + Path.GetFileName(l.Arguments[1]));
        if (HanhuaCommand.Game(paid, HanhuaEngine.Aliyun, root, glossary: Scoped).Environment.ContainsKey(HanhuaCommand.GlossaryEnv))
            throw new InvalidOperationException("No ordinary terms means no glossary for the other tool.");
        if (HanhuaCommand.Game(s, HanhuaEngine.LocalQwen, root, glossary: Both).Environment[HanhuaCommand.GlossaryEnv] != Both)
            throw new InvalidOperationException("An independent local RPG tool can still use the player's scoped terms.");
        const string keep = "A = #@context sample\r\n#@contextual B\r\nB = C";
        if (HanhuaCommand.ReviewImage(s, root, null, glossary: keep).Environment[HanhuaCommand.GlossaryEnv] != keep)
            throw new InvalidOperationException("Leave ordinary terms and unrelated comments intact.");
    }

    private static void RemoveFixture(DirectoryInfo temp)
    {
        if (temp.Parent?.FullName != Path.TrimEndingDirectorySeparator(Path.GetFullPath(Path.GetTempPath()))
            || temp.Attributes.HasFlag(FileAttributes.ReparsePoint))
            throw new InvalidOperationException("Unexpected test directory.");
        temp.Delete(recursive: true);
    }

    public static void MatchesLegacyReviewWorkOnlyWithTheSameOwner()
    {
        var temp = Directory.CreateTempSubdirectory("rpg-legacy-");
        try
        {
            var pack = temp.FullName;
            var s = new LocalChatSettings { HanhuaPackRoot = pack };
            var source = Path.Combine(pack, "original");
            var stem = new string('舟', 79) + "🌊";
            var output = Directory.CreateDirectory(Path.Combine(pack, stem + "-cn")).FullName;
            var old = Directory.CreateDirectory(Path.Combine(pack, "work", stem)).FullName;
            var current = Path.Combine(pack, "work", stem + "-cn");
            var priorOwner = Path.Combine(old, "source.txt");
            void Expect(string expected)
            {
                if (HanhuaCommand.ReviewWork(s, output) != expected)
                    throw new InvalidOperationException("The review tool must use the same work directory as the owner-checked RPG translation.");
            }
            File.WriteAllText(priorOwner, source);
            Expect(current);
            File.WriteAllText(Path.Combine(output, "来源.txt"), source);
            Expect(old);
            var otherName = stem + "-cn-ac53e4";
            var other = Directory.CreateDirectory(Path.Combine(pack, otherName)).FullName;
            File.WriteAllText(Path.Combine(other, "来源.txt"), source + "-other");
            if (HanhuaCommand.ReviewWork(s, other) != Path.Combine(pack, "work", otherName))
                throw new InvalidOperationException("Two game names sharing eighty code points must not borrow each other's review.");
            File.WriteAllText(priorOwner, source + "-other");
            Expect(current);
            File.WriteAllText(priorOwner, source + "\n" + source);
            Expect(current);
            File.WriteAllText(priorOwner, source);
            var extra = Directory.CreateDirectory(Path.Combine(pack, "output", stem)).FullName;
            File.WriteAllText(Path.Combine(extra, "source.txt"), source + "-other");
            Expect(current);
            File.WriteAllText(Path.Combine(extra, "source.txt"), source);
            Expect(old);
            Directory.CreateDirectory(current);
            Expect(current);
        }
        finally { RemoveFixture(temp); }
    }
}
