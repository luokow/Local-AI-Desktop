namespace QwenLocalChat.Core;

public sealed partial record CreativeWork
{
    // Do not resolve the whole local-writing context. Other pins and the
    // previous chapter are outside the author's single selection.
    public CreativePick? ChapterApiCard(BookChapter chapter, ChapterPin pin)
    {
        if (chapter.Pins.Count(p => p.ItemId == pin.ItemId) != 1 || !chapter.Pins.Contains(pin)
            || PinnedVersion(pin) is not { } pick || !CanUse(chapter, pick)) return null;
        if (pick.Source.IsWorkNote && (pick.Source.Session != "work/" + Id
            || pick.Source.Version != CreativePiece.Digest(pick.Source.Text))) return null;
        return pick;
    }
}

/// <summary>One review, one destination, one attempt. Never a saved draft or a local chapter instruction.</summary>
public sealed class ChapterApiSelection
{
    private sealed record Material(string Work, int Number, bool Final, AnswerSource Passage,
        AnswerSource? Detail, string? CardVersion);

    private readonly string _sessionId;
    private readonly ChatApiProfile _profile;
    private readonly CreativePiece _excerpt;
    private readonly ChapterPin? _pin;
    private readonly Material _material;
    private const int Preview = 0, Confirmed = 1, Spent = 2;
    private int _stage;

    public string Request { get; }
    // Only the author's instruction is recoverable. Material, scope and approval expire.
    public ConversationDraftRecovery RequestDraft() => new() { Input = Request, ChapterSource = _material.Passage.Id };
    public string Text { get; }

    private static InvalidOperationException Changed() => new(
        "选段、资料或连接已变化，请重新核对。 / Review the passage, pinned card and connection again.");

    private static Material Resolve(CreativeWork work, CreativePiece excerpt, ChapterPin? pin)
    {
        if (work.ChapterSource(excerpt) is not { } location || string.IsNullOrWhiteSpace(excerpt.Text))
            throw Changed();
        var chapter = location.Chapter;
        if (excerpt.OnlyChapter != chapter.Number || excerpt.Caption != chapter.Title) throw Changed();
        var range = $"{location.Start + 1}–{location.Start + location.Length}";
        var passage = new AnswerSource("book", work.Id + "/" + chapter.Id, excerpt.Text.ReplaceLineEndings("\n"),
            $"{chapter.Number} · {chapter.Title} · #{chapter.Id[..Math.Min(7,chapter.Id.Length)]} · {range}");
        AnswerSource? detail = null;
        string? version = null;
        if (pin != null)
        {
            var card = work.ChapterApiCard(chapter, pin) ?? throw Changed();
            detail = new("book", $"{work.Id}/{card.Id}/{card.Revision}",
                CreativeWork.WritingText(card).ReplaceLineEndings("\n"), $"{card.Name} · v{card.Revision}");
            version = card.Source.Version;
        }
        return new(work.Name, work.Number, chapter.Final, passage, detail, version);
    }

    public static ChapterApiSelection Create(CreativeWork work, CreativePiece excerpt, ChapterPin? pin,
        string request, ConversationSession owner, ChatApiProfile profile, bool english = false)
        => new(work, excerpt, pin, request, owner, profile, english);

    private ChapterApiSelection(CreativeWork work, CreativePiece excerpt, ChapterPin? pin,
        string request, ConversationSession owner, ChatApiProfile profile, bool english)
    {
        if (owner.IsTemporary || string.IsNullOrWhiteSpace(request) || string.IsNullOrWhiteSpace(owner.ApiScopeId)
            || owner.ApiScopeId != profile.ScopeId
            || !ChatApiStore.Supports(WorkspaceKind.Chat, profile.Protocol)) throw Changed();
        _sessionId = owner.Id;
        _profile = profile;
        _excerpt = excerpt;
        _pin = pin;
        _material = Resolve(work, excerpt, pin);
        Request = request.Trim().ReplaceLineEndings("\n");
        var passage = (english ? "Passage\n" : "选段\n") + _material.Passage.Text;
        var detail = _material.Detail is { } card ? (english ? "\n\nPinned detail\n" : "\n\n固定资料\n") + card.Text : "";
        Text = new ChatTurnInput(passage + detail + (english ? "\n\nRequest\n" : "\n\n本次要求\n") + Request, []).ModelText;
    }

    private void Validate(CreativeStudio studio, ConversationSession owner, ChatApiProfile profile)
    {
        if (owner.IsTemporary || _sessionId != owner.Id || profile != _profile || owner.ApiScopeId != _profile.ScopeId
            || studio.Works.SingleOrDefault(w => "work/" + w.Id == _excerpt.Session) is not { } work
            || Resolve(work, _excerpt, _pin) != _material) throw Changed();
    }

    public ChatQueuedTurn Confirm(CreativeStudio studio, ConversationSession owner, ChatApiProfile profile,
        bool stream, TimeSpan timeout)
    {
        // A failed check also consumes the review. Restoring an old selection
        // or connection later must never turn that failure into approval.
        if (Interlocked.CompareExchange(ref _stage, Spent, Preview) != Preview) throw Changed();
        Validate(studio, owner, profile);
        // The conversation keeps the request and verified book evidence, not
        // a second copy of the chapter or the unrelated composer contents.
        var turn = new ChatQueuedTurn(owner.Id, Request, Request, "", false, false, false, false, owner.MemosSessionId,
            owner.History.ToArray(), profile.RequestedOutputLimit ?? 0, RestoreInputOnCancel: false, PlainPrompt: Request)
        {
            Api = new ChatApiSubmission(profile, profile.Options.Stream ?? stream, timeout, 0) { Chapter = this }
        };
        Volatile.Write(ref _stage, Confirmed);
        return turn;
    }

    public AnswerEvidence TakeForDispatch(CreativeStudio studio, ConversationSession owner, ChatApiProfile profile,
        IReadOnlyList<ChatMessage> messages)
    {
        if (Interlocked.CompareExchange(ref _stage, Spent, Confirmed) != Confirmed
            || messages is not [{ Role: "user", ApiImage: null, Content: var body }] || body != Text) throw Changed();
        Validate(studio, owner, profile);
        static AnswerSource Receipt(AnswerSource source) => source with
        {
            Text = AnswerSource.Excerpt(source.Text), Reason = AnswerSource.Excerpt(source.Reason!, 240)
        };
        var items = new List<AnswerSource> { Receipt(_material.Passage) };
        if (_material.Detail is { } card) items.Add(Receipt(card));
        return AnswerEvidence.Restore(new("explicit", items)) ?? throw Changed();
    }
}
