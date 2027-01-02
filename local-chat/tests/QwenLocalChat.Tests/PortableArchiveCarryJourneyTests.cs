using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class PortableArchiveCarryTests
{
    private static string Media(string folder, string name, byte[] bytes)
    {
        var path = Path.Combine(Directory.CreateDirectory(folder).FullName, name);
        File.WriteAllBytes(path, bytes);
        return path;
    }

    private static (string Other, string Bin) History(string root, string common, string second)
    {
        var store = new ConversationSessionStore(Path.Combine(root, "data", "sessions.json"));
        var chats = new ConversationSessionWorkspace();
        var draft = ConversationSession.Create("灯塔");
        draft.DraftInput = "UNPICKED_A";
        draft.ApiScopeId = "PRIVATE_CHAT";
        var other = ConversationSession.Create("灯塔");
        other.DraftInput = "UNSELECTED_B";
        other.DraftAttachmentPaths = [common, second];
        var bin = ConversationSession.Create("灯塔");
        bin.DraftInput = "BIN_ONLY";
        chats.ReplaceAll([draft, other, bin], draft.Id);
        store.Save(chats);
        var temporary = chats.OpenTemporary(_ => { });
        temporary.DraftInput = "NEVER_TEMP";
        store.Save(chats);
        Check(chats.DiscardTemporary(temporary) && store.LoadInto(chats).Restored &&
            chats.Active.DraftInput == "UNPICKED_A" && chats.Sessions.Count == 3, "temporary or lost draft");
        bool Save() { store.Save(chats); return true; }
        Check(chats.TryActivate(other.Id, _ => { }, out _) && chats.ShelveActive(other.Id, false, Save) &&
            chats.TryActivate(bin.Id, _ => { }, out _) && chats.ShelveActive(bin.Id, true, Save), "history locations");
        return (other.Id, bin.Id);
    }

    private static void Lines(string root, CreativeStudio studio, string work)
    {
        var now = DateTimeOffset.UtcNow;
        var job = new HanhuaJob("a1b2c3d4e5f6", HanhuaKind.Game, HanhuaEngine.LocalQwen, HanhuaPhase.Inject,
            HanhuaJobStatus.Succeeded, Path.Combine(root, "game"), Path.Combine(root, "PRIVATE_WORK"),
            Path.Combine(root, "game-copy"), 2, 2, null, null, now, now);
        const string line = "待って。\\V[1]", edited = "等等我。\\V[1]", shared = "稍等。\\V[1]";
        var speakers = new[] { "甲", "乙" };
        void Map(string folder, string a, string b)
        {
            var data = Path.Combine(folder, "data");
            Media(data, "System.json", "{}"u8.ToArray());
            var events = speakers.Select((speaker, i) => new { id = i + 1, pages = new[] { new { list = new object[]
            {
                new { code = 101, indent = 0, parameters = new object[] { "", 0, 0, 2, speaker } },
                new { code = 401, indent = 0, parameters = new[] { i == 0 ? a : b } }
            } } } });
            Media(data, "Map001.json", JsonSerializer.SerializeToUtf8Bytes(new { events }));
        }
        Map(job.SourcePath, line, line);
        Map(job.OutputPath!, edited, shared);
        var rows = speakers.Select((speaker, i) => new { file = "Map001.json", kind = "message",
            owner = $"event:{i + 1}:page:0", index = 0, count = 1, speaker }).ToArray();
        var folder = Directory.CreateDirectory(job.WorkPath!).FullName;
        File.WriteAllText(Path.Combine(folder, "source.txt"), job.SourcePath);
        Media(folder, "locations.json", JsonSerializer.SerializeToUtf8Bytes(new { locations = new Dictionary<string, object> { [line] = rows } }));
        Media(folder, "ManualTransFile.json", JsonSerializer.SerializeToUtf8Bytes(new Dictionary<string, string> { [line] = shared }));
        var key = "0-" + CreativePiece.Digest(line + "\0" + 0)[..16];
        Media(folder, "正文复核.json", JsonSerializer.SerializeToUtf8Bytes(new
            { overrides = new Dictionary<string, object> { [key] = new { translation = edited } } }));
        var pending = job with { Id = "b1c2d3e4f5a6", Phase = HanhuaPhase.Translate, SourcePath = Path.Combine(root, "other-game"),
            WorkPath = null, OutputPath = null, Status = HanhuaJobStatus.Interrupted, Done = 7, Total = 10, ApiScopeId = "PRIVATE_GAME" };
        var jobs = new HanhuaJobStore(HanhuaJobStore.DefaultPath(root));
        jobs.Upsert(job);
        jobs.Upsert(pending);
        var forms = HanhuaSessionWorkspace.FromJobs([job, pending]);
        var form = forms.Sessions.Single(s => s.JobId == job.Id) with { Glossary = "光=灯火" };
        forms.Remember(form);
        forms.Remember(forms.Sessions.Single(s => s.JobId == pending.Id) with { Glossary = "UNSELECTED_TERMS" });
        new HanhuaSessionStore(Path.Combine(root, "data", "hanhua-sessions.json")).Save(forms, []);
        var index = CreativeDialogueIndex.Open(job);
        foreach (var row in index.Candidates)
        {
            var token = row.Token;
            var actual = index.ReadState(row);
            Check(actual.HasLocationOverride == (row.Speaker == "甲") &&
                actual.CurrentTranslation == (row.Speaker == "甲" ? edited : shared), "same text, different locations");
            var json = JsonSerializer.Serialize(token);
            var address = $"{token.File} · {row.Owner} · #{row.CommandIndex}";
            var pick = studio.Keep(work, StudioKind.Line, row.Speaker, new(StudioArea.Translation, form.Id,
                "game/" + job.Id + "/" + address, CreativePiece.Digest(json), address, token.Source,
                Locator: json, Context: row.Speaker));
            if (actual.HasLocationOverride) studio.AppliedLines[pick.Id] = new(token, edited, token.Snapshot);
        }
        studio.WriteNote(work, StudioKind.Term, "光", "灯火");
    }

    private static void Journey(string home)
    {
        var source = Path.Combine(home, "source");
        var root = Path.Combine(source, "local-chat");
        var data = Directory.CreateDirectory(Path.Combine(root, "data")).FullName;
        var book = new CreativeStudio();
        var a = book.NewWork("灯塔");
        var b = book.NewWork("灯塔");
        var note = book.WriteNote(b.Id, StudioKind.Passage, "结局", "UNSELECTED_B");
        a.Chapters.Add(new(Guid.NewGuid().ToString("N"), 1, "结局", "灯塔熄灭", "灯塔.txt", 0));
        var ending = a.NewVersion(a.Chapters[0].Id, "手改第二个结局\r\n灯塔亮起");
        a.Configure(ending.Id, true, null, []);
        var piece = a.Excerpt(ending.Id, ending.Text.Length - 4, 4);
        var store = new ImageSessionStore(root);
        var images = store.Load();
        var canvas = store.Import(images, Frames[0], 320, 256, "原画", ImageOrigin.Disk);
        images.NewDraft();
        var trip = book.Send(piece, StudioArea.Image, images.Active.Frame, a.Id);
        images.Active.DraftCount = 3;
        images.Active.DraftSettings = new(320, 256, 4, 1, 71);
        var material = new ImageMaterial(Guid.NewGuid().ToString("N"), "守塔人", MaterialKind.Person, store.KeepAsset(Frame("0A5353AFEEEEF79C84BE")));
        var mask = Frame("000000FFFFFFA5D99FDD");
        var rawFrame = Frame("984132FFD438182DE05A");
        images.Active.DraftPlan = new() { Materials = [material], Canvas = new(canvas.Id, canvas.PictureHash!),
            Area = new([[new(.25, .25), new(.75, .25), new(.75, .75), new(.25, .75)]], false) };
        var input = images.Active.DraftPlan.Prepare(piece.Text).Input!;
        var requestHash = Hash(JsonSerializer.SerializeToUtf8Bytes(input));
        var first = images.Begin(piece.Text);
        var third = first;
        for (byte n = 1; n <= 3; n++)
        {
            if (n > 1) third = images.BeginNext(third)!;
            var bytes = Frames[n];
            var path = store.Output(third.Id);
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllBytes(path, bytes);
            var beforeComposite = n == 3 ? rawFrame : bytes;
            File.WriteAllBytes(Path.ChangeExtension(path, ".mask.png"), mask);
            File.WriteAllBytes(Path.ChangeExtension(path, ".raw.png"), beforeComposite);
            images.Finish(third.Id, ImageState.Completed, new(third.Settings.Seed, 1, Hash(bytes),
                bytes.Length, File.GetLastWriteTimeUtc(path).Ticks, new(input.References, requestHash, Hash(Frames[0]),
                    Hash(mask), Hash(beforeComposite), 61440, 20480, n == 3 ? 61440 : 0, 0)));
        }
        images.Adopt(third);
        third.Draft = "第三张手改，下次蓝灯";
        var missing = Frame("203554205AF53AABE657");
        third.DraftPlan = new() { Materials = [new(Guid.NewGuid().ToString("N"), "蓝灯", MaterialKind.Object, Hash(missing))] };
        Check(images.Select(first.Id), "browse first while keeping third");
        store.Save(images);
        var chosen = Frames[3];
        var neighbor = Frames[4];
        var shared = Frame("803950DDDDE8C3FD0F39");
        var still = new CreativePiece(StudioArea.Image, third.Frame, third.Id, third.PictureHash!, third.Title,
            Picture: store.KeepAsset(chosen));
        book.Adopt(book.Return(trip.Id, still).Id, piece);
        book.Keep(a.Id, StudioKind.Picture, "第三张", still);
        var one = Media(Path.Combine(source, "A"), "01.png", chosen);
        var two = Media(Path.Combine(source, "B"), "01.png", neighbor);
        var common = Media(source, "common.png", shared);
        var films = new VideoSessionWorkspace();
        var film = VideoSession.Create("灯塔");
        var other = VideoSession.Create("灯塔");
        film.SetTransferredImages([(one, Hash(chosen))], true);
        other.SetTransferredImages([(two, Hash(neighbor))], true);
        film.ReferenceImagePaths = [common];
        other.ReferenceImagePaths = [common];
        film.StoryboardDraft = new([new("首镜", 4, OpeningFrame: VideoOpeningFrame.FromReturn(one, still)), new("次镜", 5)]);
        film.DraftPrompt = film.StoryboardDraft.ToPrompt();
        other.DraftPrompt = "UNSELECTED_B";
        film.ApiScopeId = "PRIVATE_SCOPE";
        film.ApiPending = new(new(new Uri("https://example.invalid/PRIVATE_HOST"), "model", "PRIVATE_SCOPE"),
            new(film.Id, "PRIVATE_FROZEN", new(), VideoMediaInputs.TextOnly), new("720p", "16:9", 10, false, 0), "PRIVATE_TASK");
        films.ReplaceAll([other, film], other.Id);
        book.Send(still, StudioArea.Video, film.Id, a.Id);
        book.Send(note.Source, StudioArea.Video, other.Id, b.Id);
        Lines(root, book, a.Id);
        var works = new CreativeStudioStore(root);
        works.Save(book);
        var videos = new VideoSessionStore(Path.Combine(data, "video-sessions.json"));
        videos.Save(films);
        var (archived, deleted) = History(root, common, two);
        var reopened = new VideoSessionWorkspace();
        Check(videos.LoadInto(reopened).Restored && reopened.ShelveActive(other.Id, false,
            () => { videos.Save(reopened); return true; }) && reopened.Active.ApiPending != null &&
            works.Load().ChapterSource(piece)?.Chapter.Text == ending.Text && File.ReadAllBytes(common).SequenceEqual(shared),
            "archiving B disturbed A");
        var workFile = Path.Combine(home, "work.laipack");
        var allFile = Path.Combine(home, "all.laibackup");
        var history = Path.Combine(home, "sessions.json");
        File.Copy(Path.Combine(data, "sessions.json"), history);
        var original = Directory.GetFiles(source, "*", SearchOption.AllDirectories)
            .ToDictionary(p => Path.GetRelativePath(source, p), p => Hash(File.ReadAllBytes(p)));
        PortableArchive.ForWork(root, a.Id).Write(workFile);
        PortableArchive.ForLibrary(root).Write(allFile);
        var offline = Path.Combine(home, "offline");
        Check(Path.GetDirectoryName(Path.GetFullPath(source)) == home && Path.GetDirectoryName(Path.GetFullPath(offline)) == home
            && new DirectoryInfo(source).LinkTarget == null && !Directory.Exists(offline), "fixture boundary");
        Directory.Move(source, offline);
        var wanted = Media(Path.Combine(home, "found"), "renamed.png", missing);
        foreach (var path in new[] { workFile, allFile })
        {
            var saved = PortableArchive.Read(path);
            bool full = saved.Kind == ArchiveKind.Library;
            var index = Index(path);
            Check(!index.Contains("PRIVATE_") && !index.Contains("NEVER_TEMP") &&
                new[] { "UNPICKED_A", "UNSELECTED_B", "UNSELECTED_TERMS", "BIN_ONLY" }.All(x => index.Contains(x) == full) &&
                saved.Assets.Any(s => s.Sha256 == Hash(neighbor)) == full &&
                saved.Assets.Single(s => s.State == AssetState.Missing).Sha256 == Hash(missing) &&
                saved.Assets.Any(s => s.State == AssetState.Excluded), "selection, exclusions or missing asset");
            var copy = saved.Restore(Directory.CreateDirectory(Path.Combine(home, saved.Kind.ToString())).FullName);
            var pics = new ImageSessionStore(copy);
            var workspace = pics.Load();
            var catalog = new CreativeStudioStore(copy).Load();
            var movieStore = new VideoSessionStore(Path.Combine(copy, "data", "video-sessions.json"));
            var movies = new VideoSessionWorkspace();
            Check(movieStore.LoadInto(movies).Restored && movies.Active.Id == film.Id &&
                movies.Active is { ApiScopeId: null, ApiPending: null } && movies.Shelved.Count == (full ? 1 : 0), "video scope");
            var kept = catalog.Works.Single(w => w.Id == a.Id);
            var from = catalog.Trips.Single(t => t.Id == trip.Id);
            var selected = catalog.BoardPictures(a.Id, catalog.Locations(a.Id, workspace, movies.Sessions), workspace).Single();
            Check(catalog.Works.Count == (full ? 2 : 1) && kept.Chapters[0].Text == "灯塔熄灭" &&
                catalog.ChapterSource(from.Source)?.Chapter is { Final: true } chapter && chapter.Text == ending.Text &&
                from.Source.Text == "灯塔亮起" && catalog.Chosen(from)?.Output.Item == third.Id &&
                workspace.Chosen(first.Frame)?.Id == third.Id && selected.Id == third.Id &&
                pics.ReadOriginalAsync(selected).GetAwaiter().GetResult()!.SequenceEqual(chosen), "chapter, excerpt or chosen version");
            var draftId = workspace.Fork(selected, true).Id;
            pics.Save(workspace);
            var fork = pics.Load().Active;
            var rebuilt = fork.DraftPlan.Prepare(fork.Draft).Input!;
            Check(fork.Id == draftId && fork.ParentId == third.Id && rebuilt.SourceId == canvas.Id &&
                Hash(JsonSerializer.SerializeToUtf8Bytes(rebuilt)) == requestHash &&
                selected.Result!.Conditioning!.Matches(rebuilt, requestHash, 320 * 256) &&
                ImageSessionStore.Matches(pics.Output(canvas.Id), Hash(Frames[0])) &&
                ImageSessionStore.Matches(Path.ChangeExtension(pics.Output(selected.Id), ".mask.png"), Hash(mask)) &&
                ImageSessionStore.Matches(Path.ChangeExtension(pics.Output(selected.Id), ".raw.png"), Hash(rawFrame)) &&
                workspace.Sessions.Any(s => s.Id == canvas.Id) == full, "old edit sources, area, mask or raw result");
            Check(fork.Draft == "灯塔亮起" && fork.DraftSettings == new ImageGenerationSettings(320, 256, 4, 1, 73) &&
                fork.DraftPlan.Materials.Single() == material && ImageSessionStore.Matches(pics.AssetPath(material.Sha256), material.Sha256) &&
                selected.Draft == third.Draft && selected.DraftPlan.Materials.Single().Sha256 == Hash(missing) &&
                !File.Exists(pics.AssetPath(Hash(missing))), "recipe, edited next prompt or missing input");
            var text = kept.Items.Select(i => i.Latest).Where(p => p.Kind == StudioKind.Line).Select(p => p.Source).ToArray();
            var receipts = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs;
            var receipt = receipts.Single(j => j.Status == HanhuaJobStatus.Succeeded);
            var forms = new HanhuaSessionStore(Path.Combine(copy, "data", "hanhua-sessions.json")).Load(receipts).Workspace;
            Check(text.Length == 2 && text.Single(p => p.Context == "甲").Item.EndsWith("event:1:page:0 · #0") &&
                text.Single(p => p.Context == "乙").Item.EndsWith("event:2:page:0 · #0") &&
                text.All(p => p.Text == "待って。\\V[1]" && p.Locator == null) && catalog.AppliedLines.Count == 0 &&
                receipts.All(j => j is { HistoryOnly: true, CanResume: false, WorkPath: null, ApiScopeId: null }) &&
                receipts.Count == (full ? 2 : 1) && receipts.Any(j => j is { Done: 7, Total: 10 }) == full &&
                forms.Sessions.Single(s => s.JobId == receipt.Id).Glossary == "光=灯火" && !File.Exists(receipt.SourcePath) &&
                kept.Items.Single(i => i.Latest.Kind == StudioKind.Term).Latest.Source.Text == "灯火", "game address, glossary or authority");
            var board = movies.Active.StoryboardDraft!;
            var opening = board.Shots[0].OpeningFrame!;
            Check(opening.ImageId == third.Id && opening.Path == movies.Active.FirstFramePath &&
                ImageSessionStore.Matches(opening.Path, Hash(chosen)) && File.ReadAllBytes(movies.Active.ReferenceImagePaths.Single()).SequenceEqual(shared),
                "opening frame or shared asset");
            board.Shots[1] = board.Shots[1] with { Action = "次镜只改灯色" };
            movies.Active.DraftPrompt = board.ToPrompt();
            movieStore.Save(movies);
            var read = new VideoSessionWorkspace();
            Check(movieStore.LoadInto(read).Restored && read.Active.StoryboardDraft!.Shots.SequenceEqual(board.Shots) &&
                read.Active.StoryboardDraft.Shots[0].Action == "首镜" && read.Active.DraftPrompt == board.ToPrompt() &&
                pics.Load().Sessions.Single(s => s.Id == third.Id).Draft == third.Draft, "second shot or other draft changed");
            if (full)
            {
                var hidden = read.Shelved.Single();
                var chats = new ConversationSessionWorkspace();
                Check(!hidden.Deleted && hidden.Session.Id == other.Id && hidden.Session.DraftPrompt == "UNSELECTED_B" &&
                    ImageSessionStore.Matches(hidden.Session.FirstFramePath!, Hash(neighbor)) &&
                    hidden.Session.ReferenceImagePaths.Single() == movies.Active.ReferenceImagePaths.Single() &&
                    new ConversationSessionStore(Path.Combine(copy, "data", "sessions.json")).LoadInto(chats).Restored &&
                    chats.Active.DraftInput == "UNPICKED_A" && chats.Shelved.Single(s => s.Deleted).Session.Id == deleted &&
                    chats.Shelved.Single(s => !s.Deleted).Session.Id == archived, "other work, draft or history locations");
            }
            var repaired = saved.Reconnect(Path.GetDirectoryName(wanted)!);
            var fixedCopy = repaired.Restore(Directory.CreateDirectory(Path.Combine(home, saved.Kind + "-reconnected")).FullName);
            Check(ImageSessionStore.Matches(new ImageSessionStore(fixedCopy).AssetPath(Hash(missing)), Hash(missing)) &&
                !File.Exists(pics.AssetPath(Hash(missing))), "reconnect touched a different copy");
            Console.WriteLine($"journey/{saved.Kind} works={catalog.Works.Count} seed={fork.DraftSettings.Seed} area=verified mask=verified raw=verified " +
                $"game={text.Length} receipts={string.Join(',', receipts.Select(j => $"{j.Done}/{j.Total}"))} " +
                $"hiddenVideos={read.Shelved.Count} recipe=reopened editedShot=2 missing=1 repaired=1");
        }
        foreach (var raw in new[] { false, true })
        {
            var subset = (raw ? PortableArchive.History(history) : PortableArchive.Read(allFile)).OnlyChats([archived]);
            var copy = subset.Restore(Directory.CreateDirectory(Path.Combine(home, raw ? "raw" : "subset")).FullName);
            var chats = new ConversationSessionWorkspace();
            Check(new ConversationSessionStore(Path.Combine(copy, "data", "sessions.json")).LoadInto(chats).Restored &&
                chats.Shelved.Single() is { Deleted: false } row && row.Session.Id == archived && row.Session.DraftInput == "UNSELECTED_B" &&
                row.Session.DraftAttachmentPaths.Count == 2 && row.Session.DraftAttachmentPaths.All(p => File.Exists(p) != raw) &&
                (raw || ImageSessionStore.Matches(row.Session.DraftAttachmentPaths[1], Hash(neighbor))) &&
                subset.Rows().Single().Location == ArchiveLocation.Archived, "selected history or attachment access");
            Console.WriteLine($"journey/history raw={raw} archived=1 available={subset.Assets.Count(s => s.Available)}");
        }
        Check(!Directory.Exists(source) && original.All(p => Hash(File.ReadAllBytes(Path.Combine(offline, p.Key))) == p.Value),
            "export or recovery mutated original records");
    }
}
