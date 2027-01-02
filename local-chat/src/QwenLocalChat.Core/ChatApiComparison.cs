namespace QwenLocalChat.Core;

/// <summary>One reviewed user message. No inherited history, credentials, attachments or implicit second request.</summary>
public sealed class ChatApiComparison
{
    private readonly ChatApiStore _store;
    private readonly TimeSpan _timeout;
    private readonly IReadOnlyList<AnswerSource> _webSelections;
    public string Question { get; }
    public string Text { get; }
    public Target A { get; }
    public Target B { get; }

    public ChatApiComparison(ChatApiStore store, string question, ChatReference? reference,
        ChatApiProfile first, ChatApiProfile second, bool defaultStream, TimeSpan timeout)
    {
        if (string.IsNullOrWhiteSpace(question) || reference is not null && !reference.ValidSnapshot())
            throw new ArgumentException(nameof(question));
        if (first.ScopeId == second.ScopeId || !ChatApiStore.Supports(WorkspaceKind.Chat, first.Protocol)
            || !ChatApiStore.Supports(WorkspaceKind.Chat, second.Protocol))
            throw new ArgumentException(nameof(second));
        _store = store;
        _timeout = timeout;
        Question = question.Trim();
        Text = new ChatTurnInput(Question, [], reference).ModelText;
        _webSelections = (reference?.Parts() ?? []).Where(part => part.IsWeb)
            .Take(16).Select(AnswerSource.WebSelection).ToArray();
        A = new Target(this, first, defaultStream);
        B = new Target(this, second, defaultStream);
    }

    public enum Status { Pending, Running, NotSent, Unknown, Rejected, Received }

    public sealed class Target
    {
        private readonly ChatApiComparison _pair;
        private int _state;
        private readonly ConversationSession _chat = ConversationSession.Create();
        public string SessionId => _chat.Id;
        public ChatApiProfile Profile { get; }
        public bool Stream { get; }
        public Status State => (Status)Volatile.Read(ref _state);
        public ChatCompletionResult? Reply { get; private set; }

        internal Target(ChatApiComparison pair, ChatApiProfile profile, bool defaultStream)
        {
            _pair = pair;
            Profile = profile;
            Stream = profile.Options.Stream ?? defaultStream;
        }

        public async Task<ChatCompletionResult> SendAsync(CancellationToken token, Action<string>? onDelta = null)
        {
            token.ThrowIfCancellationRequested();
            if ((this != _pair.A && (this != _pair.B || _pair.A.State is Status.Pending or Status.Running))
                || Interlocked.CompareExchange(ref _state, (int)Status.Running, (int)Status.Pending) != (int)Status.Pending)
                throw new InvalidOperationException();

            var outcome = Status.NotSent;
            try
            {
                var connection = _pair._store.Open(Profile, SessionId);
                if (connection.Profile.ServiceName != Profile.ServiceName
                    || connection.Profile.Evidence.Declaration != Profile.Evidence.Declaration)
                    throw new InvalidOperationException();
                token.ThrowIfCancellationRequested();
                outcome = Status.Unknown;
                Reply = await ChatApiClient.CompleteAsync(connection, [new("user", _pair.Text)],
                    Stream, _pair._timeout, onDelta, token).ConfigureAwait(false);
                outcome = Status.Received;
                return Reply;
            }
            catch (ApiUsageUnavailableException)
            {
                outcome = Status.NotSent;
                throw;
            }
            catch (ChatApiRequestException error) when (error.StatusCode is >= 300 and < 500 and not 408)
            {
                outcome = Status.Rejected;
                throw;
            }
            finally { Volatile.Write(ref _state, (int)outcome); }
        }

        internal ConversationSession Result(string title)
        {
            if (State != Status.Received || Reply is not { } reply) throw new InvalidOperationException();
            if (_chat.History.Count != 0) return _chat;
            // The source is authorized once. Later turns may reuse only the bare question
            // and this provider's answer, through the normal same-scope history policy.
            var turn = Guid.NewGuid().ToString("N");
            _chat.Title = title;
            _chat.ApiScopeId = Profile.ScopeId;
            _chat.LastFinishReason = reply.FinishReason;
            _chat.UpdatedAt = DateTimeOffset.Now;
            _chat.History.Add(new("user", _pair.Question) { TurnId = turn, ApiScopeId = Profile.ScopeId });
            _chat.History.Add(ChatApiHistory.RecordReply(new("assistant", reply.Content) { TurnId = turn,
                Evidence = new AnswerEvidence("ignored", _pair._webSelections) }, Profile.ScopeId, reply.FinishReason));
            _chat.Transcript.Add(new("你", _pair.Question) { TurnId = turn });
            _chat.Transcript.Add(new(TranscriptPresentationPolicy.AssistantLabel, reply.Content) { TurnId = turn });
            return _chat;
        }
    }
}

public sealed partial class ConversationSessionWorkspace
{
    /// <summary>Insert only a completed pair. An interrupted save can be retried without another API call.</summary>
    public ConversationSession SaveComparison(ChatApiComparison.Target target, string title, ConversationSessionStore store)
    {
        var result = target.Result(title);
        if (Find(result.Id) is { } existing)
            return ReferenceEquals(existing, result) ? result : throw new InvalidOperationException();
        _sessions.Add(result);
        try
        {
            ApplySort();
            store.Save(this);
            return result;
        }
        catch
        {
            _sessions.Remove(result);
            throw;
        }
    }
}
