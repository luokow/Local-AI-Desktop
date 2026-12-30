using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatRouteAcceptanceTests
{
    private const string KeyA = "fixture-route-alpha-01";
    private const string KeyB = "fixture-route-bravo-02";
    private const string KeyC = "fixture-route-charlie-03";
    private const string OldScope = "1070cafe1070cafe1070cafe1070cafe";
    private const string Shared = "same-model";
    private const string Second = "second-model";
    private const string Name = "同名服务";
    private const ChatApiProtocol Chat = ChatApiProtocol.ChatCompletions;
    private const ChatApiProtocol Other = ChatApiProtocol.XApiKeyChat;

    // Program.cs registers Action delegates. Let exceptions reach that runner unchanged.
    public static void LegacyQueueAndReopen() => LegacyQueueAndReopenAsync().GetAwaiter().GetResult();
    public static void TwinRoutesAndCancellation() => TwinRoutesAndCancellationAsync().GetAwaiter().GetResult();
    public static void QueuedModelAndKeyRotation() => QueuedModelAndKeyRotationAsync().GetAwaiter().GetResult();

    // A .107 submission must survive an unrelated addition and a display-only rename.
    // The wire observations below are literals, independent of the selected profile.
    private static async Task LegacyQueueAndReopenAsync()
    {
        using var root = new Workspace();
        using var server = Listen();
        var addressA = Origin(server) + "/a/v1";
        var addressB = Origin(server) + "/b/v1";
        Write107(root, addressA);
        var store = root.Store;
        var sessions = root.Reopen();
        var left = sessions.Active;
        var a1 = store.LoadAll().Single();
        Check(left.Id == "left" && left.ApiScopeId == OldScope && a1.ScopeId == OldScope,
            "The .107 session and protected connection no longer refer to each other.");
        var routeA = new Route("/a/v1", Shared, KeyA);
        await SendAsync(server, store, Snapshot(store, left, "接着走"), routeA, "过桥", "旧问", "旧答", "接着走");
        SeedPair(left, "接着走", "过桥");

        var queue = new SessionJobQueue<ChatQueuedTurn>(turn => turn.SessionId);
        queue.Enqueue(Snapshot(store, left, "左一"));
        var editor = root.Store;
        var a2 = editor.SaveModel(a1, true, a1.ServiceName, Chat, addressA, Second, "", new(73, 0.25, false));
        var b1 = editor.SaveModel(null, false, Name, Other, addressB, Shared, KeyB, new(151, 0.75, true));
        var right = sessions.CreateAndActivate(_ => { });
        Check(right.ApiScopeId is null, "Creating a session inherited the active API route.");
        right.Title = left.Title;
        right.ApiScopeId = b1.ScopeId;
        queue.Enqueue(Snapshot(store, right, "右一"));

        editor.SaveModel(a2, false, Name, Chat, addressA, Second, "", a2.Options);
        var b2 = editor.SaveModel(b1, true, Name, Other, addressB, Second, "", new(117, 0.5, false));
        var catalog = store.LoadAll();
        Check(a1.ServiceId == a2.ServiceId && b1.ServiceId == b2.ServiceId && a1.ServiceId != b1.ServiceId
              && catalog.Count == 4 && catalog.All(p => p.ServiceName == Name)
              && new[] { a1, a2, b1, b2 }.Select(p => p.ScopeId).Distinct().Count() == 4,
            "Two services with the same display name and model names lost their distinct bindings.");

        // Drain each job while the other same-title conversation is active.
        var first = Take(queue, left);
        Check(store.Open(Submission(first).Profile).Profile.ServiceName == Name,
            "A queued route used stale service metadata after a rename.");
        await SendAsync(server, store, first, routeA, "左答一", "旧问", "旧答", "接着走", "过桥", "左一");
        SeedPair(left, "左一", "左答一");
        Activate(sessions, left);
        await SendAsync(server, store, Take(queue, right), new("/b/v1", Shared, KeyB, true, 151, 0.75, true),
            "右答一", "右一");
        SeedPair(right, "右一", "右答一");

        left.ApiScopeId = a2.ScopeId;
        var withdrawn = Snapshot(store, left, "撤回左二", defaultStream: true);
        queue.Enqueue(withdrawn);
        Activate(sessions, right);
        right.ApiScopeId = b2.ScopeId;
        queue.Enqueue(Snapshot(store, right, "右二", defaultStream: true));
        Activate(sessions, left);
        Check(queue.TryRemove(left.Id, out var removed) && removed is { RestoreInputOnCancel: true }
              && removed.TurnId == withdrawn.TurnId && removed.SubmittedInput == "撤回左二"
              && removed.Api?.Profile.ScopeId == a2.ScopeId && queue.Position(right.Id) == 1,
            "Withdrawing A lost its recovery payload or removed B.");
        queue.Enqueue(Snapshot(store, left, "左二", defaultStream: true));
        var routeB2 = new Route("/b/v1", Second, KeyB, true, 117, 0.5);
        await SendAsync(server, store, Take(queue, right), routeB2, "右答二", "右二");
        SeedPair(right, "右二", "右答二");
        Activate(sessions, right);
        var routeA2 = new Route("/a/v1", Second, KeyA, false, 73, 0.25);
        await SendAsync(server, store, Take(queue, left), routeA2, "左答二", "左二");
        SeedPair(left, "左二", "左答二");
        Check(queue.Count == 0, "A withdrawn turn remained eligible for delivery.");

        left.DraftInput = "左边未发";
        left.DraftAttachmentPaths = ["private/left.txt"];
        new ConversationSessionStore(root.Sessions).Save(sessions);
        sessions = root.Reopen();
        store = root.Store;
        var savedLeft = sessions.Find(left.Id)!;
        var savedRight = sessions.Active;
        Check(savedRight.Id == right.Id && savedRight.ApiScopeId == b2.ScopeId
              && savedLeft is { DraftInput: "左边未发", DraftAttachmentPaths: ["private/left.txt"] }
              && savedLeft.ApiScopeId == a2.ScopeId && savedLeft.History.Count == 8 && savedRight.History.Count == 4,
            "Reopen lost the selected session, one model binding, prior history or the neighboring draft.");
        await SendAsync(server, store, Snapshot(store, savedRight, "再问右"), routeB2, "仍是右",
            "右二", "右答二", "再问右");
        Activate(sessions, savedLeft);
        // Remove fixture-only draft data before submitting a plain text prompt.
        savedLeft.DraftInput = "";
        savedLeft.DraftAttachmentPaths.Clear();
        await SendAsync(server, store, Snapshot(store, savedLeft, "再问左"), routeA2, "仍是左",
            "左二", "左答二", "再问左");
        savedLeft.ApiScopeId = OldScope;
        await SendAsync(server, store, Snapshot(store, savedLeft, "回原模型"), routeA, "新起点", "回原模型");
        Check(sessions.CreateAndActivate(_ => { }).ApiScopeId is null,
            "A new session after reopening the catalog did not default to local.");
    }

    // Even endpoint, model, protocol, options and labels coincide. Only the saved
    // identities distinguish these credentials. Both responses must be live at cancellation.
    private static async Task TwinRoutesAndCancellationAsync()
    {
        using var root = new Workspace();
        using var other = new Workspace();
        using var server = Listen();
        var endpoint = Origin(server) + "/twins/v1";
        var store = root.Store;
        var foreign = other.Store;
        var a = store.SaveModel(null, false, Name, Chat, endpoint, Shared, KeyA, new(Stream: true));
        var b = store.SaveModel(null, false, Name, Chat, endpoint, Shared, KeyB, new(Stream: true));
        var c = foreign.SaveModel(null, false, Name, Chat, endpoint, Shared, KeyC, new(Stream: true));
        Check(a.ServiceId != b.ServiceId && a.ScopeId != b.ScopeId, "Identical labels merged two services.");
        var left = Session("left", a);
        var right = Session("right", b);
        var elsewhere = Session("left", c);
        SeedPair(left, "只供甲", "甲上文");
        SeedPair(right, "只供乙", "乙上文");
        SeedPair(elsewhere, "只供丙", "丙上文");
        var first = Snapshot(store, left, "甲在途");
        var second = Snapshot(store, right, "乙在途");
        var third = Snapshot(foreign, elsewhere, "丙独立");
        RejectOpen(foreign, Submission(first).Profile, "A different workspace accepted a queued local identity.");
        RejectOpen(store, Submission(third).Profile, "A foreign scope fell back to a local namesake.");
        RejectOpen(store, a with { ServiceId = b.ServiceId }, "A mixed service/scope snapshot was accepted.");

        await using var one = await CaptureAsync(server, store, first, new("/twins/v1", Shared, KeyA, stream: true),
            "只供甲", "甲上文", "甲在途");
        await one.PreviewAsync("甲片段");
        await using var two = await CaptureAsync(server, store, second, new("/twins/v1", Shared, KeyB, stream: true),
            "只供乙", "乙上文", "乙在途");
        await two.PreviewAsync("乙片段");
        await one.CancelAsync("甲片段");
        await two.FinishStreamAsync("乙片段", "乙结尾");
        await SendAsync(server, foreign, third, new("/twins/v1", Shared, KeyC, stream: true),
            "丙确认", "只供丙", "丙上文", "丙独立");

        // Return to A through a different service with exactly the same visible settings.
        left.ApiScopeId = b.ScopeId;
        SeedPair(left, "甲窗选乙", "乙答");
        left.ApiScopeId = a.ScopeId;
        SeedPair(left, "甲窗回甲", "新甲答");
        await SendAsync(server, store, Snapshot(store, left, "甲再问"), new("/twins/v1", Shared, KeyA, stream: true),
            "甲确认", "甲窗回甲", "新甲答", "甲再问");
    }

    // Changing one model's parameters fences just that queued model. Rotating
    // the shared credential must fence both models, without disturbing service B.
    private static async Task QueuedModelAndKeyRotationAsync()
    {
        using var root = new Workspace();
        using var server = Listen();
        var store = root.Store;
        var editor = root.Store;
        var url = Origin(server) + "/rotate/v1";
        var first = editor.SaveModel(null, false, Name, Chat, url, Shared, KeyA, new());
        var sibling = editor.SaveModel(first, true, Name, Chat, url, Second, "", new(40, 0.25));
        var other = editor.SaveModel(null, false, Name, Chat, url, Second, KeyB, new(40, 0.25));
        var main = Session("one", first);
        var extra = Session("two", sibling);
        var neighbor = Session("three", other);
        SeedPair(main, "主模型旧问", "主模型旧答");
        SeedPair(extra, "副模型旧问", "副模型旧答");
        SeedPair(neighbor, "相邻旧问", "相邻旧答");
        var queue = new SessionJobQueue<ChatQueuedTurn>(turn => turn.SessionId);
        queue.Enqueue(Snapshot(store, extra, "旧参数排队"));
        queue.Enqueue(Snapshot(store, main, "主模型不变"));
        queue.Enqueue(Snapshot(store, neighbor, "相邻不变"));
        RejectOpen(store, sibling with { ScopeId = other.ScopeId },
            "An added model could borrow an identical model's scope from the other service.");

        var changed = editor.SaveModel(sibling, false, Name, Chat, url, Second, "", new(41, 0.25));
        RejectOpen(store, Submission(Take(queue, extra)).Profile, "The former model parameters still opened.");
        Check(changed.ScopeId != sibling.ScopeId, "Editing parameters retained the old history scope.");
        await SendAsync(server, store, Take(queue, main), new("/rotate/v1", Shared, KeyA),
            "主答", "主模型旧问", "主模型旧答", "主模型不变");
        extra.ApiScopeId = changed.ScopeId;
        await SendAsync(server, store, Snapshot(store, extra, "新参数"), new("/rotate/v1", Second, KeyA, false, 41, 0.25),
            "新参数答", "新参数");
        SeedPair(extra, "新参数", "新参数答");
        queue.Enqueue(Snapshot(store, main, "轮换前主模型"));
        queue.Enqueue(Snapshot(store, extra, "轮换前副模型"));

        var rotated = editor.SaveModel(changed, false, Name, Chat, url, Second, KeyC, changed.Options);
        await SendAsync(server, store, Take(queue, neighbor), new("/rotate/v1", Second, KeyB, false, 40, 0.25),
            "相邻答", "相邻旧问", "相邻旧答", "相邻不变");
        RejectOpen(store, Submission(Take(queue, main)).Profile, "A sibling queued under the retired credential opened.");
        RejectOpen(store, Submission(Take(queue, extra)).Profile, "A queued request followed a credential change.");
        var freshMain = Current(root.Store, rotated, Shared);
        Check(freshMain.ScopeId != first.ScopeId && rotated.ScopeId != changed.ScopeId,
            "Credential rotation failed to separate both old histories.");
        main.ApiScopeId = freshMain.ScopeId;
        extra.ApiScopeId = rotated.ScopeId;
        await SendAsync(server, root.Store, Snapshot(store, main, "新主"), new("/rotate/v1", Shared, KeyC),
            "主确认", "新主");
        await SendAsync(server, root.Store, Snapshot(store, extra, "新副"), new("/rotate/v1", Second, KeyC, false, 41, 0.25),
            "副确认", "新副");
        SeedPair(main, "新主", "主确认");
        SeedPair(extra, "新副", "副确认");

        // A model ID is a route, unlike the service's display label in the legacy case.
        queue.Enqueue(Snapshot(store, extra, "改名之前"));
        queue.Enqueue(Snapshot(store, main, "兄弟改名"));
        var renamed = editor.SaveModel(rotated, false, Name, Chat, url, "renamed-model", "", rotated.Options);
        RejectOpen(store, rotated, "The retired model ID was accepted.");
        CheckFreshStart(store, renamed, extra, "改名后");
        var restored = editor.SaveModel(renamed, false, Name, Chat, url, Second, "", renamed.Options);
        RejectOpen(store, Submission(Take(queue, extra)).Profile, "Restoring a model name revived its queued request.");
        RejectOpen(store, renamed, "The intermediate model ID remained open.");
        CheckFreshStart(store, restored, extra, "改回后");
        await SendAsync(server, store, Take(queue, main), new("/rotate/v1", Shared, KeyC),
            "主模型仍在", "新主", "主确认", "兄弟改名");
    }

    // Deliberately no listener and no CompleteAsync. Only Open may decide whether
    // an old submission is still usable, even when all visible fields match again.
    public static void RemovedScopesStayOffline()
    {
        using var root = new Workspace();
        const string url = "http://127.0.0.1:45107/offline/v1";
        var store = root.Store;
        var editor = root.Store;
        var first = editor.SaveModel(null, false, Name, Chat, url, Shared, KeyA, new());
        var extra = editor.SaveModel(first, true, Name, Chat, url, Second, "", new());
        var twin = editor.SaveModel(null, false, Name, Chat, url, Second, KeyB, new());
        var sessions = new ConversationSessionWorkspace();
        var left = sessions.EnsureBootstrap();
        left.ApiScopeId = extra.ScopeId;
        SeedPair(left, "删除前", "删除前答");
        var right = sessions.CreateAndActivate(_ => { });
        right.ApiScopeId = twin.ScopeId;
        SeedPair(right, "同名邻居", "邻居答");
        var queue = new SessionJobQueue<ChatQueuedTurn>(turn => turn.SessionId);
        queue.Enqueue(Snapshot(store, left, "等待删除"));
        queue.Enqueue(Snapshot(store, right, "仍有效"));
        new ConversationSessionStore(root.Sessions).Save(sessions);

        editor.RemoveModel(extra);
        RejectOpen(store, extra, "Missing model fell back to its sibling or a namesake in B.");
        var replacement = editor.SaveModel(Current(editor, first, Shared), true, Name, Chat, url, Second, "", new());
        RejectOpen(store, Submission(Take(queue, left)).Profile, "A recreated model revived a queued submission.");
        Check(replacement.ScopeId != extra.ScopeId && store.Open(first).Profile.ScopeId == first.ScopeId,
            "Recreating one model reused its old scope or invalidated its sibling.");
        var intact = Submission(Take(queue, right));
        var restored = root.Reopen();
        var stale = restored.Find(left.Id)!;
        Check(stale.ApiScopeId == extra.ScopeId && restored.Active.ApiScopeId == twin.ScopeId
              && store.LoadAll().All(p => p.ScopeId != stale.ApiScopeId),
            "Reopening rebound an unavailable selection to a different route.");
        CheckFreshStart(store, replacement, stale, "模型重建");
        stale.ApiScopeId = replacement.ScopeId;
        SeedPair(stale, "新模型", "新模型答");
        queue.Enqueue(Snapshot(store, stale, "等待服务重建"));

        editor.RemoveService(replacement);
        RejectOpen(store, first, "Deleting a service left its first model usable.");
        RejectOpen(store, replacement, "Deleted service silently selected the surviving twin.");
        var newFirst = editor.SaveModel(null, false, Name, Chat, url, Shared, KeyA, new());
        var newExtra = editor.SaveModel(newFirst, true, Name, Chat, url, Second, "", new());
        RejectOpen(store, first, "An identical service revived its predecessor's first model.");
        RejectOpen(store, Submission(Take(queue, stale)).Profile, "An identical service revived a queued sibling.");
        RejectOpen(store, extra, "Recreating both service and model revived the original scope.");
        CheckFreshStart(root.Store, newExtra, stale, "服务重建");
        Check(store.Open(intact.Profile).Profile.ScopeId == twin.ScopeId
              && ChatApiHistory.Build(restored.Active.History, intact.Profile.ScopeId, "仍有效", intact.HistoryRounds)
                 .Select(m => m.Content).SequenceEqual(new[] { "同名邻居", "邻居答", "仍有效" }),
            "Deletion or recreation damaged the other service's queued route or context.");

        // A route mismatch alone can reject Open even when a stale history scope was reused.
        var moved = editor.SaveModel(newExtra, false, Name, Chat, url + "/moved", Second, KeyA, new());
        var movedMain = Current(editor, moved, Shared);
        Check(moved.ScopeId != newExtra.ScopeId && movedMain.ScopeId != newFirst.ScopeId
              && movedMain.Endpoint == moved.Endpoint && moved.Endpoint != newExtra.Endpoint,
            "The new address did not isolate both model histories.");
        RejectOpen(store, newFirst, "Moving a service left a sibling eligible for dispatch.");
        RejectOpen(store, newExtra, "Moving a service left its old endpoint eligible for dispatch.");
        var back = editor.SaveModel(moved, false, Name, Chat, url, Second, KeyA, new());
        RejectOpen(store, newFirst, "An endpoint round trip revived a previous sibling.");
        RejectOpen(store, newExtra, "An endpoint round trip revived the old route.");
        RejectOpen(store, movedMain, "The intermediate destination was still usable.");
        var backMain = Current(editor, back, Shared);
        Check(backMain.ScopeId != movedMain.ScopeId && back.ScopeId != moved.ScopeId
              && backMain.Endpoint == newFirst.Endpoint && back.Endpoint == newExtra.Endpoint,
            "Restoring the address retained a moved model's history or the wrong destination.");
        var protocol = editor.SaveModel(back, false, Name, Other, url, Second, KeyA, new());
        var protocolMain = Current(editor, protocol, Shared);
        RejectOpen(store, backMain, "A protocol change left an old sibling usable.");
        RejectOpen(store, back, "The previous authentication protocol was still usable.");
        Check(protocol.ScopeId != back.ScopeId && protocolMain.ScopeId != backMain.ScopeId
              && store.Open(protocol).Profile.Protocol == Other && store.Open(protocolMain).Profile.Protocol == Other
              && store.Open(twin).Profile.Protocol == Chat, "The new protocol escaped its service or missed a sibling.");
    }

    private static void CheckFreshStart(ChatApiStore store, ChatApiProfile selected, ConversationSession session, string prompt)
    {
        var connection = store.Open(selected);
        Check(connection.Profile.ScopeId == selected.ScopeId && session.History.Count >= 2
              && ChatApiHistory.Build(session.History, connection.Profile.ScopeId, prompt, 8)
                    is [{ Role: "user", Content: var text }] && text == prompt,
            "A replacement inherited previous text or could not accept a fresh question.");
    }

    private static void RejectOpen(ChatApiStore store, ChatApiProfile expected, string reason)
    {
        try { store.Open(expected); }
        catch (InvalidOperationException) { return; }
        throw new InvalidOperationException(reason);
    }

    private static ChatApiProfile Current(ChatApiStore store, ChatApiProfile service, string model)
        => store.LoadAll().Single(p => p.ServiceId == service.ServiceId && p.Model == model);

    private static ConversationSession Session(string id, ChatApiProfile profile)
        => new() { Id = id, Title = "同名对话", ApiScopeId = profile.ScopeId };

    private static void Activate(ConversationSessionWorkspace workspace, ConversationSession session)
        => Check(workspace.TryActivate(session.Id, _ => { }, out var active) && active.Id == session.Id,
            "Could not switch to the requested conversation by ID.");

    // Synthetic committed turns only. WinUI owns actual commits, selection and draft recovery.
    private static void SeedPair(ConversationSession owner, string question, string answer)
    {
        var id = Guid.NewGuid().ToString("N");
        owner.History.Add(new ChatMessage("user", question) { TurnId = id, ApiScopeId = owner.ApiScopeId });
        owner.History.Add(new ChatMessage("assistant", answer) { TurnId = id, ApiScopeId = owner.ApiScopeId });
        owner.Transcript.Add(new("你", question) { TurnId = id });
        owner.Transcript.Add(new("AI", answer) { TurnId = id });
    }

    private static ChatQueuedTurn Snapshot(ChatApiStore store, ConversationSession owner, string prompt, bool defaultStream = false)
    {
        var profile = store.LoadAll().Single(p => p.ScopeId == owner.ApiScopeId);
        return new ChatQueuedTurn(owner.Id, prompt, prompt, prompt, false, false, false, false,
            owner.MemosSessionId, owner.History.ToArray(), 512, RestoreInputOnCancel: true, PlainPrompt: prompt)
        {
            Api = new ChatApiSubmission(profile, profile.Options.Stream ?? defaultStream, TimeSpan.FromSeconds(15), 8)
        };
    }

    private static ChatApiSubmission Submission(ChatQueuedTurn turn)
        => turn.Api ?? throw new InvalidOperationException("A queued API job lost its submission.");

    private static ChatQueuedTurn Take(SessionJobQueue<ChatQueuedTurn> queue, ConversationSession owner)
    {
        var next = queue.Dequeue() ?? throw new InvalidOperationException("Missing queued job.");
        Check(next.SessionId == owner.Id && Submission(next).Profile.ScopeId == owner.ApiScopeId,
            "The queued conversation or submitted scope changed before dispatch.");
        return next;
    }

    private static TcpListener Listen()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        return listener;
    }

    private static string Origin(TcpListener server) => $"http://127.0.0.1:{((IPEndPoint)server.LocalEndpoint).Port}";

    private static async Task SendAsync(TcpListener server, ChatApiStore store, ChatQueuedTurn turn, Route target,
        string answer, params string[] rows)
    {
        await using var exchange = await CaptureAsync(server, store, turn, target, rows);
        await exchange.AnswerAsync(answer);
        Check(!server.Pending(), "A request was duplicated or a cancelled job reached the gateway.");
    }

    private static async Task<Exchange> CaptureAsync(TcpListener server, ChatApiStore store, ChatQueuedTurn turn,
        Route expected, params string[] rows)
    {
        var api = Submission(turn);
        var connection = store.Open(api.Profile);
        Check(connection.Profile == store.LoadAll().Single(p => p.ScopeId == api.Profile.ScopeId)
              && connection.Profile.Endpoint.AbsoluteUri == Origin(server) + expected.Path,
            "Open returned a stale profile or unexpected destination. Request withheld.");
        var messages = ChatApiHistory.Build(turn.RequestHistory, api.Profile.ScopeId, turn.UserMessage, api.HistoryRounds);
        var exchange = new Exchange(connection, messages, api);
        try
        {
            await exchange.ReceiveAsync(server, expected, rows);
            return exchange;
        }
        catch
        {
            await exchange.DisposeAsync();
            throw;
        }
    }

    // One connection per captured request, with a separate cancellation source and
    // visible prefix. Gates are actual received bytes and deltas, never timing sleeps.
    private sealed class Exchange : IAsyncDisposable
    {
        private readonly CancellationTokenSource _stop = new();
        private readonly CancellationTokenSource _guard = new(TimeSpan.FromSeconds(20));
        private readonly TaskCompletionSource<string> _first = new(TaskCreationOptions.RunContinuationsAsynchronously);
        private readonly StringBuilder _visible = new();
        private readonly Task<ChatCompletionResult> _reply;
        private TcpClient? _peer;

        internal Exchange(ChatApiConnection connection, IReadOnlyList<ChatMessage> messages, ChatApiSubmission api)
        {
            _reply = ChatApiClient.CompleteAsync(connection, messages, api.Stream, api.Timeout,
                delta => { _visible.Append(delta); _first.TrySetResult(delta); }, _stop.Token);
        }

        internal async Task ReceiveAsync(TcpListener server, Route expected, string[] rows)
        {
            var incoming = server.AcceptTcpClientAsync(_guard.Token).AsTask();
            if (await Task.WhenAny(incoming, _reply) == _reply)
            {
                await _reply;
                throw new InvalidOperationException("Completion bypassed the selected loopback server.");
            }
            _peer = await incoming;
            await expected.VerifyAsync(_peer.GetStream(), rows, _guard.Token);
        }

        private static string Headers(string type) =>
            $"HTTP/1.1 200 OK\r\nContent-Type: {type}; charset=utf-8\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n";

        private static string Chunk(string data) => $"{Encoding.UTF8.GetByteCount(data):X}\r\n{data}\r\n";

        private ValueTask WriteAsync(string data)
            => _peer!.GetStream().WriteAsync(Encoding.UTF8.GetBytes(data), _guard.Token);

        internal async Task AnswerAsync(string answer)
        {
            var json = JsonSerializer.Serialize(new
            {
                choices = new[] { new { index = 0, message = new { role = "assistant", content = answer }, finish_reason = "stop" } }
            });
            await WriteAsync(Headers("application/json") + Chunk(json) + "0\r\n\r\n");
            var result = await _reply.WaitAsync(_guard.Token);
            Check(result.Content == answer && result.FinishReason == "stop", "The selected request received the wrong reply.");
        }

        private static string Event(string text, string? finish)
            => "data: " + JsonSerializer.Serialize(new
            {
                choices = new[] { new { index = 0, delta = new { content = text }, finish_reason = finish } }
            }) + "\n\n";

        internal async Task PreviewAsync(string text)
        {
            await WriteAsync(Headers("text/event-stream") + Chunk(Event(text, null)));
            var signal = await Task.WhenAny(_first.Task, _reply).WaitAsync(_guard.Token);
            if (signal == _reply) await _reply;
            Check(signal == _first.Task && await _first.Task == text && !_reply.IsCompleted,
                "The expected partial response did not reach its own live callback.");
        }

        internal async Task CancelAsync(string partial)
        {
            Check(!_reply.IsCompleted, "Starting the other stream already ended the first request.");
            _stop.Cancel();
            try { await _reply.WaitAsync(TimeSpan.FromSeconds(4)); }
            catch (OperationCanceledException) when (_reply.IsCanceled)
            {
                Check(_visible.ToString() == partial, "Cancellation mixed or lost response fragments.");
                return;
            }
            throw new InvalidOperationException("A cancelled stream completed as a successful answer.");
        }

        internal async Task FinishStreamAsync(string first, string last)
        {
            Check(!_reply.IsCompleted, "Cancelling one conversation also ended the other.");
            await WriteAsync(Chunk(Event(last, "stop") + "data: [DONE]\n\n") + "0\r\n\r\n");
            var result = await _reply.WaitAsync(_guard.Token);
            Check(result.Content == first + last && result.FinishReason == "stop" && _visible.ToString() == first + last,
                "The surviving stream lost its own response or received a cancelled fragment.");
        }

        public async ValueTask DisposeAsync()
        {
            _stop.Cancel();
            _guard.Cancel();
            _peer?.Dispose();
            // Also observe a pending client when a wire assertion aborted the exchange.
            try { await _reply.WaitAsync(TimeSpan.FromSeconds(4)); }
            catch (Exception) when (_reply.IsCanceled || _reply.IsFaulted) { }
            finally { _stop.Dispose(); _guard.Dispose(); }
        }
    }

    private sealed class Route(string prefix, string model, string key, bool xApiKey = false,
        int? maxTokens = null, double? temperature = null, bool stream = false)
    {
        internal string Path { get; } = prefix + "/chat/completions";

        internal async Task VerifyAsync(NetworkStream socket, string[] rows, CancellationToken token)
        {
            // Latin-1 preserves byte counts even if a JSON writer emits unescaped UTF-8.
            using var reader = new StreamReader(socket, Encoding.Latin1, false, 1024, leaveOpen: true);
            async Task<string> Line() => await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
            Check((await Line()).StartsWith($"POST {Path} HTTP/", StringComparison.Ordinal),
                "The wire path did not match the intended service.");
            var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            while (await Line() is { Length: > 0 } line)
            {
                var colon = line.IndexOf(':');
                Check(colon > 0 && headers.TryAdd(line[..colon], line[(colon + 1)..].Trim()),
                    "Malformed or duplicated request header.");
            }
            Check(headers.Remove(xApiKey ? "x-api-key" : "Authorization", out var credential)
                  && credential == (xApiKey ? key : "Bearer " + key), "Wrong service key or authentication scheme.");
            Check(!new[] { "Authorization", "x-api-key", "api-key", "x-goog-api-key" }.Any(headers.ContainsKey)
                  && !headers.Values.Any(v => v.Contains(KeyA) || v.Contains(KeyB) || v.Contains(KeyC)),
                "An extra credential was sent to the selected service.");

            var body = new StringBuilder();
            async Task Read(int count)
            {
                Check(count > 0 && count <= 32768 - body.Length, "Unexpected request size.");
                var chars = new char[count];
                Check(await reader.ReadBlockAsync(chars.AsMemory(), token) == count, "Incomplete request body.");
                body.Append(chars);
            }
            if (headers.TryGetValue("Content-Length", out var length))
                await Read(int.Parse(length, CultureInfo.InvariantCulture));
            else
            {
                Check(string.Equals(headers.GetValueOrDefault("Transfer-Encoding"), "chunked", StringComparison.OrdinalIgnoreCase),
                    "Unknown request framing.");
                while (true)
                {
                    var count = int.Parse((await Line()).Split(';')[0], NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                    if (count == 0) break;
                    await Read(count);
                    Check(await Line() == "", "Invalid chunk boundary.");
                }
                Check(await Line() == "", "Unexpected request trailers.");
            }

            // Rows are literal user/assistant pairs followed by the one submitted question.
            var expected = new Dictionary<string, object>
            {
                ["model"] = model,
                ["stream"] = stream,
                ["messages"] = rows.Select((content, i) => new { role = i % 2 == 0 ? "user" : "assistant", content }).ToArray()
            };
            if (maxTokens.HasValue) expected["max_tokens"] = maxTokens.Value;
            if (temperature.HasValue) expected["temperature"] = temperature.Value;
            using var actual = JsonDocument.Parse(Encoding.Latin1.GetBytes(body.ToString()));
            Check(JsonElement.DeepEquals(JsonSerializer.SerializeToElement(expected), actual.RootElement),
                $"Wrong model, options, history or private fields on {Path} for {model} ({rows[^1]}).");
        }
    }

    private sealed class Workspace : IDisposable
    {
        private readonly DirectoryInfo _root = Directory.CreateTempSubdirectory("local-ai-route-");
        internal ChatApiStore Store => new(_root.FullName);
        internal string Data => Path.Combine(_root.FullName, "data");
        internal string Sessions => Path.Combine(Data, "sessions.json");

        internal ConversationSessionWorkspace Reopen()
        {
            var sessions = new ConversationSessionWorkspace();
            var load = new ConversationSessionStore(Sessions).LoadInto(sessions, backupOnError: false);
            Check(load.Restored && load.Warning is null, "Could not reopen the synthetic workspace.");
            return sessions;
        }

        public void Dispose() => _root.Delete(recursive: true);
    }

    // Independently reproduce the four-field .107 envelope. Calling the candidate's
    // Save here could make an upgrade test exercise only its new catalog format.
    private static void Write107(Workspace root, string baseAddress)
    {
        Directory.CreateDirectory(root.Data);
        var clear = JsonSerializer.SerializeToUtf8Bytes(new
        {
            Endpoint = baseAddress + "/chat/completions", Model = Shared, ScopeId = OldScope, ApiKey = KeyA
        });
        var pin = GCHandle.Alloc(clear, GCHandleType.Pinned);
        var output = default(Blob);
        try
        {
            var input = new Blob { Length = clear.Length, Data = pin.AddrOfPinnedObject() };
            // Current-user DPAPI, no prompt, no external file or saved credential.
            if (!CryptProtectData(ref input, 0, 0, 0, 0, 1, out output))
                throw new InvalidOperationException("Could not create the synthetic .107 DPAPI fixture.");
            var ciphertext = new byte[output.Length];
            Marshal.Copy(output.Data, ciphertext, 0, ciphertext.Length);
            File.WriteAllBytes(Path.Combine(root.Data, "chat-api.bin"), ciphertext);
        }
        finally
        {
            CryptographicOperations.ZeroMemory(clear);
            pin.Free();
            if (output.Data != 0) LocalFree(output.Data);
        }
        File.WriteAllText(root.Sessions, $$"""
            {"version":1,"activeId":"left","sessions":[
              {"id":"left","title":"同名对话","apiScopeId":"{{OldScope}}",
               "history":[
                 {"role":"user","content":"旧问","turnId":"old","apiScopeId":"{{OldScope}}"},
                 {"role":"assistant","content":"旧答","turnId":"old","apiScopeId":"{{OldScope}}"}],
               "transcript":[{"label":"你","text":"旧问","turnId":"old"},{"label":"AI","text":"旧答","turnId":"old"}]}
            ]}
            """);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Blob
    {
        internal int Length;
        internal IntPtr Data;
    }

    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [DllImport("crypt32.dll", ExactSpelling = true)]
    private static extern bool CryptProtectData(ref Blob input, IntPtr description, IntPtr entropy,
        IntPtr reserved, IntPtr prompt, uint flags, out Blob output);

    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [DllImport("kernel32.dll", ExactSpelling = true)]
    private static extern IntPtr LocalFree(IntPtr memory);

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }
}
