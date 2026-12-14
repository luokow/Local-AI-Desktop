using QwenLocalChat.Core;

internal static class HanhuaGameCopyTests
{
    public static void Run()
    {
        var root = Directory.CreateTempSubdirectory("local-ai-play-");
        try
        {
            var pack = root.CreateSubdirectory("汉化工具");
            var source = root.CreateSubdirectory("游戏 & 空格");
            var output = pack.CreateSubdirectory("副本-cn");
            var record = Path.Combine(output.FullName, "来源.txt");
            File.WriteAllText(record, source.FullName);
            foreach (var folder in new[] { source, output })
            {
                File.WriteAllText(Path.Combine(folder.CreateSubdirectory("data").FullName, "System.json"), "{}");
                File.WriteAllText(Path.Combine(folder.FullName, "Game.exe"), "test only");
            }
            var game = new HanhuaJob("demo", HanhuaKind.Game, HanhuaEngine.LocalQwen, HanhuaPhase.Inject,
                HanhuaJobStatus.Running, source.FullName, null, output.FullName, 0, 0, null, null,
                DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
            HanhuaGameCopy? Find(HanhuaJob row) => HanhuaGameCopy.Resolve(row, pack.FullName);
            void Reject(HanhuaJob row)
            {
                if (Find(row) is not null) throw new InvalidOperationException("Unexpected play target for " + row);
            }
            Reject(game);
            Reject(game with { Status = HanhuaJobStatus.Failed });
            var done = game with { Status = HanhuaJobStatus.Succeeded };
            Reject(done with { GameReady = false });
            Reject(done with { GameReady = false, Status = HanhuaJobStatus.Cancelled });
            Reject(done with { Kind = HanhuaKind.Image });
            Reject(done with { OutputPath = source.FullName });
            if (HanhuaGameCopy.Resolve(done, source.FullName) != null) throw new Exception("Wrong pack");
            var ready = game with { GameReady = true };
            var running = Find(ready) ?? throw new Exception("No early launch");
            var start = running.VerifiedStart();
            if (start.WorkingDirectory != output.FullName || start.FileName != Path.Combine(output.FullName, "Game.exe")
                || start.UseShellExecute || start.Arguments.Length != 0 || start.ArgumentList.Count != 0)
                throw new Exception("Launch must not invoke a shell, the original, or a copied script.");
            if (Find(done) != running || Find(ready with { Status = HanhuaJobStatus.Cancelled }) != running)
                throw new Exception("Finishing or stopping preview discovery lost the game.");
            if (Find(done with { SourcePath = root.FullName }) != running)
                throw new Exception("Selected parent did not resolve its game.");
            if (!running.Covers(root.FullName) || !running.Covers(source.FullName) || !running.Covers(output.FullName)
                || running.Covers(root.CreateSubdirectory("different").FullName))
                throw new Exception("Different selections of the same running game were not recognized.");
            var store = new HanhuaJobStore(Path.Combine(root.FullName, "jobs.json"));
            store.Upsert(ready);
            if (Find(store.MarkInterruptedIfRunning()!) != running) throw new Exception("Reopen lost the checked result");
            store.Upsert(done with { GameReady = false });
            Reject(store.Load().Jobs.Single());
            if (HanhuaGameCopy.Resolve(done with { OutputPath = output.FullName }, pack.FullName) is null)
                throw new Exception("An existing completed translation should remain available.");
            var flow = HanhuaProgressStatus.FromJob(ready, TimeSpan.FromSeconds(8));
            if (!flow.PhaseText.Contains("贴图") || !flow.PhaseText.Contains("启动") || flow.Determinate)
                throw new Exception("Readiness and the optional scan need distinct status");
            File.WriteAllText(record, root.FullName);
            Reject(done);
            File.WriteAllText(record, source.FullName);
            File.WriteAllText(Path.Combine(output.FullName, "data", "System.json"), "");
            Reject(done);
            File.WriteAllText(Path.Combine(output.FullName, "data", "System.json"), "{}");
            File.WriteAllText(start.FileName, "different");
            try { running.VerifiedStart(); throw new Exception("Changed executable accepted."); }
            catch (IOException) { }
            File.Delete(start.FileName);
            Reject(done);

            var electron = root.CreateSubdirectory(source.Name + "-简中");
            var generic = done with { OutputPath = electron.FullName, Phase = HanhuaPhase.Copy };
            foreach (var folder in new[] { source, electron })
            {
                File.WriteAllText(Path.Combine(folder.CreateSubdirectory("resources").FullName, "app.asar"), "payload");
                File.WriteAllText(Path.Combine(folder.FullName, "Story.exe"), "this game");
            }
            var direct = Find(generic) ?? throw new Exception("A single copied game was not recognized");
            if (direct.VerifiedStart().FileName != Path.Combine(electron.FullName, "Story.exe"))
                throw new Exception("Wrong launcher");
            File.WriteAllText(Path.Combine(electron.FullName, "Other.exe"), "ambiguous");
            Reject(generic);
            File.Delete(Path.Combine(electron.FullName, "Other.exe"));
            File.Move(Path.Combine(electron.FullName, "Story.exe"), Path.Combine(electron.FullName, "setup.exe"));
            File.WriteAllText(Path.Combine(source.FullName, "setup.exe"), "this game");
            Reject(generic);
        }
        finally { root.Delete(recursive: true); }
    }
}
