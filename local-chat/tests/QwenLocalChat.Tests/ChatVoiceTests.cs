using QwenLocalChat.Core;

internal static class ChatVoiceTests
{
    private static void Check(bool condition, string reason)
    {
        if (!condition) throw new InvalidOperationException(reason);
    }

    public static void Draft()
    {
        const string original = "  结局 A\r渡船回港。  ";
        var a = new ConversationSession { Id = "A", Title = "渡船", DraftInput = original,
            DraftAttachmentPaths = ["附件 A"], ApiScopeId = "A-local" };
        var b = new ConversationSession { Id = "B", Title = "渡船", DraftInput = original };
        var reopened = new ConversationSession { Id = "A", Title = "渡船", DraftInput = original };
        var draft = new ChatVoiceDraft(a, original);
        Check(draft.Undo(a, original) == null, "cancelled draft produced an undo");
        Check(draft.Append(b, original, "错稿") == null && draft.Append(reopened, original, "旧稿") == null,
            "draft moved across sessions or reopen");
        Check(draft.Append(a, "手改", "旧稿") == null && draft.Append(a, original, " \r") == null,
            "overwrote an edit or accepted blank input");
        var next = draft.Append(a, original, "明早出发。");
        Check(next == "  结局 A\r渡船回港。  \r明早出发。", "expected explicit append after original");
        Check(draft.Append(a, original, "重复") == null, "same confirmation accepted twice");
        Check(draft.Undo(b, next!) == null && draft.Undo(reopened, next!) == null &&
            draft.Undo(a, next + "手改") == null, "undid another draft");
        Check(draft.Undo(a, next!) == original && draft.Undo(a, next!) == null, "expected single exact undo");
        Check(a.History.Count == 0 && a.DraftInput == original && a.DraftAttachmentPaths.SequenceEqual(["附件 A"]) &&
            a.ApiScopeId == "A-local" && b.DraftInput == original, "preview modified conversation data");
        Check(new ChatVoiceDraft(b, "").Append(b, "", "Hi\rthere") == "Hi\rthere", "empty input gained a newline");
        Check(new ChatVoiceDraft(a, "A\r").Append(a, "A\r", "B") == "A\rB", "extra blank line");
    }

    private sealed class Audio : IPassageAudio
    {
        public int Plays, Pauses;
        public bool Disposed;
        public event Action<bool>? Ended;
        public void Play() => Plays++;
        public void Pause() => Pauses++;
        public void Complete(bool failed = false) => Ended?.Invoke(failed);
        public void Dispose() => Disposed = true;
    }

    public static void Reading() => ReadingAsync().GetAwaiter().GetResult();

    private static async Task ReadingAsync()
    {
        const string selected = "渡船回港。";
        var pending = new TaskCompletionSource<IPassageAudio>();
        var stale = new Audio();
        var next = new Audio();
        var valid = true;
        var received = new List<string>();
        CancellationToken first = default;
        var reader = new PassageReader(() => valid);
        Task<IPassageAudio> Prepare(string text, CancellationToken token)
        {
            received.Add(text);
            if (received.Count > 1) return Task.FromResult<IPassageAudio>(next);
            first = token;
            return pending.Task;
        }
        await reader.StartAsync(" \r", Prepare);
        Check(received.Count == 0, "blank selection reached synthesis");
        var delayed = reader.StartAsync(selected, Prepare);
        Check(reader.State == PassageState.Preparing && received.SequenceEqual([selected]),
            "only the selected passage should reach the audio boundary");
        await reader.StartAsync("double click", Prepare);
        reader.Stop();
        Check(first.IsCancellationRequested && received.Count == 1, "late synthesis still scheduled");
        await reader.StartAsync("B", Prepare);
        pending.SetResult(stale);
        await delayed;
        Check(stale.Disposed && stale.Plays == 0 && next.Plays == 1 && reader.State == PassageState.Playing,
            "late result played over a new reading");
        reader.TogglePause();
        Check(next.Pauses == 1 && reader.State == PassageState.Paused, "pause did not reach player");
        reader.TogglePause();
        Check(next.Plays == 2 && reader.State == PassageState.Playing, "resume did not reach same player");
        next.Complete();
        Check(next.Disposed && reader.State == PassageState.Finished, "end did not release playback");
        next = new Audio();
        await reader.StartAsync("C", Prepare);
        reader.TogglePause();
        valid = false;
        reader.TogglePause();
        Check(next.Disposed && next.Plays == 1 && reader.State == PassageState.Stopped, "resumed a previous session");
        valid = true;
        var accepted = new TaskCompletionSource<IPassageAudio>();
        var late = reader.StartAsync("D", (_, _) => accepted.Task);
        valid = false;
        var switched = new Audio();
        accepted.SetResult(switched);
        await late;
        Check(switched.Disposed && switched.Plays == 0, "started after switch");
        valid = true;
        await reader.StartAsync("E", (_, _) => throw new InvalidOperationException("disabled"));
        Check(reader.State == PassageState.Failed, "missing voice or device looked ready");
        next = new Audio();
        await reader.StartAsync("F", Prepare);
        next.Complete(failed: true);
        Check(next.Disposed && reader.State == PassageState.Failed, "device failure lost");
        next = new Audio();
        await reader.StartAsync("G", Prepare);
        reader.Stop();
        next.Complete();
        Check(next.Disposed && reader.State == PassageState.Stopped, "late completion erased stop");
    }
}
