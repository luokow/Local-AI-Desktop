using System.Text.Json;
using QwenLocalChat.Core;

internal static class CreativeDialogueTests
{
    public static void Run()
    {
        var root = Directory.CreateTempSubdirectory("creative-dialogue-");
        try
        {
            var fixture = Fixture.Create(root);
            if (Environment.GetEnvironmentVariable("LOCAL_AI_REVIEW_TEST_PYTHON") is { Length: > 0 } python &&
                Environment.GetEnvironmentVariable("LOCAL_AI_REVIEW_TEST_PACK") is { Length: > 0 } toolPack)
            {
                var probe = Fixture.Create(root.CreateSubdirectory("actual"));
                probe.TestWriterAsync(new(python,toolPack)).GetAwaiter().GetResult();
            }
            var index = CreativeDialogueIndex.Open(fixture.Job);
            if (index.Candidates.Count != 2) throw new Exception("Only the two indexed dialogue locations should be available.");
            var first = index.Candidates.Single(candidate => candidate.Speaker == "アヤ");
            var second = index.Candidates.Single(candidate => candidate.Speaker == "リコ");
            if (first.CommandIndex != 0 || second.CommandIndex != 0 || first.Token.File != "Map001.json" || second.Token.File != "Map001.json")
                throw new Exception("The regression requires same-map, same-command-index dialogue in separate events.");
            if (second.After.SingleOrDefault() != "リコの後の一言。")
                throw new Exception("Following dialogue must be exposed instead of the choice-only after context.");

            var firstState = index.ReadState(first);
            var secondState = index.ReadState(second);
            if (!firstState.HasLocationOverride || firstState.CurrentTranslation != fixture.FirstEdit)
                throw new Exception("The existing first-location hand edit was not reported.");
            if (secondState.HasLocationOverride || secondState.CurrentTranslation != fixture.Global)
                throw new Exception("The second same-text location inherited a first-location edit.");

            var preview = index.Preview(second, "米露诺娅，请留步。\\V[1]");
            if (preview.Before.CurrentTranslation != fixture.Global)
                throw new Exception("Normal location preview lost its current global translation.");
            Reject(() => index.Preview(second, "米露诺娅，请留步。"), "A missing control code was accepted.");
            Reject(() => index.Preview(second, fixture.Global + "\r\n二\r三\n四\n五"),
                "A five-line proposal would cause another 101 header and must not reach the writer.");
            _ = index.Preview(second,fixture.Global + "\n二\n三\n四");
            var launch = index.BuildApply(preview, fixture.Tool);
            if (!launch.Arguments.Contains("--scope") || !launch.Arguments.Contains("location")
                || !launch.Arguments.Contains("--location") || !launch.Arguments.Contains("1")
                || !launch.Arguments.Contains("--apply"))
                throw new Exception("The normal writer was not constrained to the second location.");

            Reject(() => index.BuildApply(index.Preview(first,fixture.Global),fixture.Tool), "An explicit hand edit was overwritten.");
            fixture.RewriteContext();
            var contextual = CreativeDialogueIndex.Open(fixture.Job);
            var row = contextual.Candidates[1];
            var local = contextual.Preview(row,fixture.Global);
            if (local.Before.Baseline != fixture.Context || local.Before.CurrentTranslation != fixture.Context ||
                local.Before.HasLocationOverride || !local.Before.DiffersFromGlobal)
                throw new Exception("The contextual first pass was mistaken for an independent hand edit.");
            _ = contextual.BuildApply(local,fixture.Tool);
            _ = contextual.VerifyUndone(new(row.Token,fixture.Global,row.Token.Snapshot) { Previous = fixture.Context });
            fixture.RewriteContext(stale:true);
            var stale = CreativeDialogueIndex.Open(fixture.Job);
            Reject(() => stale.BuildApply(stale.Preview(stale.Candidates[1],fixture.Global),fixture.Tool),
                "An out-of-date first pass authorized overwriting an unknown difference.");
            fixture.CopySourceToChinese();
            fixture.WriteReviewOverride();
            index = CreativeDialogueIndex.Open(fixture.Job);
            second = index.Candidates[1];

            // The candidate is deliberately bound to event:2. A stale original and
            // an owner that points at the wrong event/page must both be rejected.
            File.AppendAllText(fixture.SourceMap, " ");
            Reject(() => index.Preview(second, "米露诺娅，请留步。\\V[1]"), "Changed original was accepted.");

            fixture.RewriteSource();
            fixture.RewriteLocations(owner: "event:2:page:1");
            var wrongPage = CreativeDialogueIndex.Open(fixture.Job).Candidates.Single(candidate => candidate.Speaker == "リコ");
            Reject(() => CreativeDialogueIndex.Open(fixture.Job).ReadState(wrongPage), "Missing page was accepted.");
            fixture.RewriteLocations(owner: "event:99:page:0");
            var wrongOwner = CreativeDialogueIndex.Open(fixture.Job).Candidates.Single(candidate => candidate.Speaker == "リコ");
            Reject(() => CreativeDialogueIndex.Open(fixture.Job).ReadState(wrongOwner), "Wrong event owner was read by command index alone.");
            fixture.ChangeEarlierLength();
            var shifted = CreativeDialogueIndex.Open(fixture.Job);
            var shiftedRow = shifted.Candidates.Single(x => x.Speaker == "リコ");
            if (shifted.ReadState(shiftedRow).CurrentTranslation != fixture.Global)
                throw new Exception("A changed number of earlier translated lines shifted the next location.");
            fixture.ChangeEarlierLength(split:true);
            var ambiguous = CreativeDialogueIndex.Open(fixture.Job);
            Reject(() => ambiguous.ReadState(ambiguous.Candidates.Single(x => x.Speaker == "リコ")),
                "Ambiguous split boxes should require manual review.");
            fixture.RewriteLocations(owner: "event:2:page:0", index: 99);
            var wrongIndex = CreativeDialogueIndex.Open(fixture.Job).Candidates.Single(candidate => candidate.Speaker == "リコ");
            Reject(() => CreativeDialogueIndex.Open(fixture.Job).ReadState(wrongIndex), "Wrong command index was accepted.");
        }
        finally { root.Delete(recursive: true); }
    }

    private static void Reject(Action action, string message)
    {
        try { action(); throw new Exception(message); }
        catch (InvalidOperationException) { }
    }

    private sealed class Fixture
    {
        private readonly DirectoryInfo _root;
        public string Source { get; }
        public string Copy { get; }
        public string Work { get; }
        public string SourceMap => Path.Combine(Source, "data", "Map001.json");
        public string Global { get; } = "米露诺娅，请等一下。\\V[1]";
        public string FirstEdit { get; } = "米露诺娅，等我一下。\\V[1]";
        public HanhuaJob Job { get; }
        public CreativeDialogueToolSettings Tool { get; }

        private Fixture(DirectoryInfo root, string source, string copy, string work, HanhuaJob job, CreativeDialogueToolSettings tool)
            => (_root, Source, Copy, Work, Job, Tool) = (root, source, copy, work, job, tool);

        public static Fixture Create(DirectoryInfo root)
        {
            var source = root.CreateSubdirectory("source").FullName;
            var copy = root.CreateSubdirectory("copy").FullName;
            var work = root.CreateSubdirectory("work").FullName;
            var pack = root.CreateSubdirectory("pack").FullName;
            Directory.CreateDirectory(Path.Combine(source, "data"));
            Directory.CreateDirectory(Path.Combine(copy, "data"));
            Directory.CreateDirectory(Path.Combine(pack, "tools"));
            File.WriteAllText(Path.Combine(pack, "tools", "rm_text_review.py"), "# test seam only");
            File.WriteAllText(Path.Combine(source, "data", "System.json"), "{}");
            File.WriteAllText(Path.Combine(copy, "data", "System.json"), "{}");
            var fixture = new Fixture(root, source, copy, work,
                new("creative", HanhuaKind.Game, HanhuaEngine.LocalQwen, HanhuaPhase.Inject, HanhuaJobStatus.Succeeded,
                    source, work, copy, 2, 2, null, null, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow),
                new(Environment.ProcessPath!, pack));
            fixture.RewriteSource();
            fixture.CopySourceToChinese();
            fixture.RewriteLocations(owner: null);
            File.WriteAllText(Path.Combine(work, "source.txt"), source);
            Write(Path.Combine(work, "ManualTransFile.json"), new Dictionary<string, string> { [Original] = fixture.Global });
            fixture.WriteReviewOverride();
            return fixture;
        }

        private const string Original = "ミルノア、待って。\\V[1]";

        public void RewriteSource()
        {
            Write(SourceMap, Map(Original, Original));
        }

        public async Task TestWriterAsync(CreativeDialogueToolSettings tools)
        {
            var review = Path.Combine(Work,"正文复核.json");
            var map = Path.Combine(Copy,"data","Map001.json");
            var system = Path.Combine(Copy,"data","System.json");
            File.WriteAllText(Path.Combine(Copy,"来源.txt"),Source);
            File.Delete(review);
            Write(map,Map(Global,Global));
            var index = CreativeDialogueIndex.Open(Job);
            var proposal = index.Preview(index.Candidates[0],FirstEdit);
            var request = index.BuildApply(proposal,tools);
            // Establish a real tool baseline. The first decision is intentionally saved without --apply.
            foreach (var args in new[] { request.Arguments.Take(6).Append("--apply").ToArray(),
                request.Arguments.Where(s => s != "--apply").ToArray() })
            {
                var code = await new HanhuaProcessHost().RunAsync(request with { Arguments=args },_=>{},_=>{},default);
                if (code != 0) throw new Exception("Real review tool setup failed.");
            }
            var oldMap = File.ReadAllBytes(map);
            var oldReview = File.ReadAllBytes(review);
            var oldSystem = File.ReadAllBytes(system);
            void Intact()
            {
                if (!File.ReadAllBytes(map).SequenceEqual(oldMap) || !File.ReadAllBytes(review).SequenceEqual(oldReview))
                    throw new Exception("Unconfirmed game data or decisions leaked.");
            }
            var active = CreativeDialogueIndex.Open(Job);
            var seen = active.ReadState(active.Candidates[0]);
            if (seen.CurrentTranslation != Global || !seen.HasLocationOverride) throw new Exception("No pending neighbour.");
            var chosen = active.Preview(active.Candidates[1],"等一等！\\V[1]\n我马上来。");
            File.WriteAllText(system,"{\"gameTitle\":\"external\"}");
            var blocked = false;
            try { await active.CommitAsync(chosen,null,tools,_=>throw new Exception("Unexpected write"),default); }
            catch (InvalidOperationException e) when (e.Message.Contains("工具外")) { blocked = true; }
            if (!blocked) throw new Exception("Missed unrelated external change.");
            Intact();
            File.WriteAllBytes(system,oldSystem);
            try { await active.CommitAsync(chosen,null,tools,_=>throw new IOException("test-receipt"),default); }
            catch (IOException e) when (e.Message=="test-receipt") { }
            Intact();
            CreativeDialogueUndoToken? proof = null;
            await active.CommitAsync(chosen,null,tools,u=>proof=u,default);
            var reopened = CreativeDialogueIndex.Open(Job);
            var first = reopened.ReadState(reopened.Candidates[0]);
            if (proof == null || !first.HasLocationOverride || first.CurrentTranslation != Global ||
                reopened.ReadState(reopened.Candidates[1]).CurrentTranslation != chosen.Proposed)
                throw new Exception("A pending change was applied or the chosen line was missed.");
            await reopened.CommitAsync(reopened.Preview(reopened.Candidates[1],chosen.Proposed),proof,tools,u=>proof=u,default);
            Intact();
            if (proof != null) throw new Exception("Unexpected undo token.");
            Console.WriteLine("PASS configured tool - pending neighbour, system conflict, failed receipt, two lines, exact undo");
        }

        public void ChangeEarlierLength(bool split = false)
        {
            RewriteSource();
            CopySourceToChinese();
            RewriteLocations(owner:null,index:2);
            void Shift(string path,bool translated)
            {
                var map = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(path))!;
                var commands = map["events"]![2]!["pages"]![0]!["list"]!.AsArray();
                var target = commands[1]!["parameters"]![0]!.DeepClone();
                commands[3]!["parameters"]![0] = target;
                commands[1]!["parameters"]![0] = "冒頭";
                if (translated)
                {
                    commands.Insert(2,commands[1]!.DeepClone());
                    commands[2]!["parameters"]![0] = "追加";
                    if (split) commands.Insert(2,commands[0]!.DeepClone());
                }
                Write(path,map);
            }
            Shift(SourceMap,false);
            Shift(Path.Combine(Copy,"data","Map001.json"),true);
        }

        public void CopySourceToChinese()
        {
            Write(Path.Combine(Copy, "data", "Map001.json"), Map(FirstEdit, Global));
        }

        public void RewriteLocations(string? owner, int index = 0)
        {
            var rows = new object[]
            {
                new { file = "Map001.json", kind = "message", owner = owner ?? "event:1:page:0", index, count = 1,
                    speaker = "アヤ", before = Array.Empty<string>(), following = new[] { "アヤの後の一言。" } },
                new { file = "Map001.json", kind = "message", owner = owner ?? "event:2:page:0", index, count = 1,
                    speaker = "リコ", before = Array.Empty<string>(), following = new[] { "リコの後の一言。" } },
            };
            Write(Path.Combine(Work, "locations.json"), new { locations = new Dictionary<string, object[]> { [Original] = rows } });
        }

        public string Context => "ミル，请稍候。\\V[1]";
        public void RewriteContext(bool stale = false)
        {
            Write(Path.Combine(Copy,"data","Map001.json"),Map(FirstEdit,Context));
            // Generated independently using position_translation.game_key for the Riko location above.
            const string key = "e6f14608a43437d57227d604f8bba5460021b4e2b06f80c4fcb9f01a3f38970c";
            Write(Path.Combine(Work,"正文复核.json"),new
            {
                overrides = new Dictionary<string,object> { [LocationKey(Original,0)] = new { translation = FirstEdit } },
                initial_context = new Dictionary<string,object> { [key] = new { @base = stale ? "stale" : Global,translation = Context } }
            });
        }

        public void WriteReviewOverride()
        {
            var key = LocationKey(Original, 0);
            Write(Path.Combine(Work, "正文复核.json"), new { overrides = new Dictionary<string, object> { [key] = new { translation = FirstEdit } } });
        }

        private static string LocationKey(string source, int ordinal)
        {
            var bytes = System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(source + "\0" + ordinal));
            return ordinal + "-" + Convert.ToHexString(bytes).ToLowerInvariant()[..16];
        }

        private static object Map(string first, string second) => new
        {
            events = new object?[]
            {
                null,
                Event(1, "アヤ", first, "アヤの後の一言。"),
                Event(2, "リコ", second, "リコの後の一言。"),
            }
        };

        private static object Event(int id, string speaker, string line, string following) => new
        {
            id,
            pages = new[]
            {
                new
                {
                    list = new object[]
                    {
                        new { code = 101, indent = 0, parameters = new object[] { "", 0, 0, 2, speaker } },
                        new { code = 401, indent = 0, parameters = new[] { line } },
                        new { code = 101, indent = 0, parameters = new object[] { "", 0, 0, 2, speaker } },
                        new { code = 401, indent = 0, parameters = new[] { following } },
                    }
                }
            }
        };

        private static void Write(string path, object value) =>
            File.WriteAllText(path, JsonSerializer.Serialize(value), System.Text.Encoding.UTF8);
    }
}
