using System.Security.Cryptography;
using System.Text.Json;

namespace QwenLocalChat.Core;

public enum VideoTrialState { None, Unconfirmed, QueryOnly }

public sealed partial class ChatApiStore
{
    private sealed record TrialMarker(string Scope, string? TaskId);

    // An editor trial has its own lifecycle, never a draft's pending row or output file.
    private string TrialPath(string scope)
    {
        if (_workspace != WorkspaceKind.Video || !Guid.TryParseExact(scope, "N", out _))
            throw new InvalidOperationException();
        return _path + "." + scope + ".trial";
    }

    private TrialMarker? ReadTrial(string scope)
    {
        if (PresetFile.ReadBytes(TrialPath(scope)) is not { } bytes) return null;
        try
        {
            var clear = UserProtection.Transform(bytes, protect: false);
            try
            {
                var marker = JsonSerializer.Deserialize<TrialMarker>(clear);
                if (marker?.Scope == scope) return marker;
            }
            finally { CryptographicOperations.ZeroMemory(clear); }
        }
        catch (Exception error) when (error is CryptographicException or JsonException) { }
        return new(scope, null); // An unreadable marker must never allow a fresh POST.
    }

    private void MarkTrial(string scope, string? task)
    {
        var clear = JsonSerializer.SerializeToUtf8Bytes(new TrialMarker(scope, task));
        try { WriteProtected(TrialPath(scope), UserProtection.Transform(clear, protect: true)); }
        finally { CryptographicOperations.ZeroMemory(clear); }
    }

    public VideoTrialState VideoTrial(ChatApiProfile expected) => ReadTrial(expected.ScopeId) switch
    {
        null => VideoTrialState.None, { TaskId: null } => VideoTrialState.Unconfirmed, _ => VideoTrialState.QueryOnly
    };

    private void ProtectVideoTrial(IEnumerable<ModelEntry> affected)
    {
        if (_workspace == WorkspaceKind.Video && affected.Any(m => ReadTrial(m.ScopeId) != null))
            throw new InvalidOperationException(Pick("视频试发尚未结束。先查询或结束跟踪，再修改这项连接。",
                "A video test is pending. Check its result or end tracking before changing this connection."));
    }

    private void SaveVideoReceipt(ChatApiProfile target, ApiTrialReceipt receipt)
    {
        Locked(() =>
        {
            var catalog = ReadCatalog();
            var (service, model) = Resolve(catalog, target, editing: false);
            service.Models[service.Models.IndexOf(model)] = model with { Evidence = model.Evidence.WithReceipt(receipt) };
            WriteEvidence(catalog, []);
            return true;
        });
    }

    public async Task SubmitVideoTrialAsync(ChatApiProfile target, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var path = TrialPath(target.ScopeId);
        using var lease = PresetFile.LockForUpdate(path);
        var connection = Locked(() =>
        {
            var current = Open(target).AsTrial();
            if (ReadTrial(target.ScopeId) is not null)
                throw new InvalidOperationException(Pick("已有试发记录，请先核对。", "Check the existing sample first."));
            token.ThrowIfCancellationRequested();
            MarkTrial(target.ScopeId, null);
            return current;
        });
        var id = await MediaApiClient.SubmitVideoAsync(connection, MediaApiClient.VideoSample(connection.Profile), [], token)
            .ConfigureAwait(false);
        MarkTrial(target.ScopeId, id);
        SaveVideoReceipt(target, ApiTrialReceipt.VideoId);
    }

    public async Task<VideoPollStatus> QueryVideoTrialAsync(ChatApiProfile target, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var path = TrialPath(target.ScopeId);
        using var lease = PresetFile.LockForUpdate(path);
        var connection = Open(target).AsTrial();
        if (ReadTrial(target.ScopeId)?.TaskId is not { } id)
            throw new InvalidOperationException(Pick("没有可查询的试发编号。", "No sample task ID to query."));
        var output = path + "." + NewId() + ".tmp";
        try
        {
            var status = await MediaApiClient.PollVideoAsync(connection, MediaApiClient.VideoSample(connection.Profile, id),
                output, token).ConfigureAwait(false);
            if (status == VideoPollStatus.Completed)
            {
                using (var file = File.OpenRead(output))
                {
                    var header = new byte[12];
                    await file.ReadExactlyAsync(header, token).ConfigureAwait(false);
                    if (!header.AsSpan(4, 4).SequenceEqual("ftyp"u8)) throw new InvalidDataException();
                }
                SaveVideoReceipt(target, ApiTrialReceipt.VideoId | ApiTrialReceipt.VideoDownload);
                File.Delete(path);
            }
            return status;
        }
        finally { File.Delete(output); }
    }

    public void EndVideoTrial(ChatApiProfile target)
    {
        var path = TrialPath(target.ScopeId);
        using var lease = PresetFile.LockForUpdate(path);
        _ = Open(target);
        File.Delete(path);
    }
}
