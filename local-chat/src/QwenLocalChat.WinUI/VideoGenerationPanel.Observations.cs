using System.Diagnostics;
using System.Net.Http;
using System.Text.Json;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private VideoRunHistory? _filmHistory;
    private sealed class Measurement(VideoRunKey key, Uri endpoint, bool resumed)
    {
        public readonly VideoRunKey Key = key;
        public readonly Uri Endpoint = endpoint;
        public readonly bool Resumed = resumed;
        public readonly Stopwatch Time = Stopwatch.StartNew();
        public double NextSample;
        public int? Ram, Vram;
    }
    private Measurement? _measurement;
    private static readonly HttpClient VideoStats = new(new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false })
    {
        MaxResponseContentBufferSize = 128 * 1024,
        Timeout = TimeSpan.FromSeconds(2)
    };

    private void ObserveTake(VideoQueuedJob job, string? promptId)
    {
        var text = job.Origin?.Editor.Text ?? job.Prompt;
        var profile = CurrentProfile;
        _measurement = new(VideoRunKey.From(profile.Id, text, job.Settings, job.Media.Mode, job.Origin?.WorkflowSha256 ?? WorkflowIdentity().Hash),
            new Uri(profile.Service.BaseUri, "system_stats"), !string.IsNullOrWhiteSpace(promptId) || job.ResumeRequested);
        ObserveResources();
    }

    private async void ObserveResources()
    {
        if (_measurement is not { } sample || _detaching || !sample.Endpoint.IsLoopback
            || sample.Time.Elapsed.TotalSeconds < sample.NextSample) return;
        sample.NextSample = sample.Time.Elapsed.TotalSeconds + 20;
        static int? Free(JsonElement item, string key, int? previous)
        {
            if (item.ValueKind != JsonValueKind.Object || !item.TryGetProperty(key, out var value)
                || value.ValueKind != JsonValueKind.Number || !value.TryGetDouble(out var bytes) || bytes is < 0 or > 1e15) return previous;
            return Math.Min(previous ?? int.MaxValue,(int)(bytes/1048576));
        }
        try
        {
            using var reply = JsonDocument.Parse(await VideoStats.GetByteArrayAsync(sample.Endpoint, _reviewStop.Token));
            if (_detaching || _measurement != sample || reply.RootElement.ValueKind != JsonValueKind.Object) return;
            if (reply.RootElement.TryGetProperty("system",out var system))
                sample.Ram = Free(system,"ram_free",sample.Ram);
            if (reply.RootElement.TryGetProperty("devices",out var devices) && devices.ValueKind == JsonValueKind.Array && devices.GetArrayLength()>0)
                sample.Vram = Free(devices[0],"vram_free",sample.Vram);
        }
        catch (Exception ex) when (ex is not OutOfMemoryException) { /* Optional. Never block or restart the service. */ }
    }

    private void FinishObservation(VideoClipVersion? clip, string? error = null, bool cancelled = false)
    {
        var sample = _measurement;
        _measurement = null;
        if (sample == null || _detaching) return;
        var result = cancelled ? "cancelled" : sample.Resumed ? "resumed" : clip != null ? "ok"
            : VideoRunHistory.FailureType(error);
        _filmHistory?.Record(clip?.Id ?? Guid.NewGuid().ToString("N"),sample.Key,sample.Time.Elapsed.TotalSeconds,
            result,sample.Ram,sample.Vram);
    }

    private void MarkChoice(VideoSession owner, VideoClipVersion version, string choice)
    {
        if (version.Edit?.Film is { } film)
        {
            foreach (var scene in film.Scenes)
                if (scene.ClipId is { } id) _filmHistory?.Mark(id,choice);
        }
        else if (owner.GenerationFor(version) is { } original) _filmHistory?.Mark(original.Id,choice);
    }

    private static string EstimateTime(double elapsed)
    {
        var seconds = Math.Max(1,(int)Math.Round(elapsed));
        return seconds < 90 ? Pick($"{seconds} 秒",$"{seconds} s") : Pick($"{seconds / 60d:0.#} 分钟",$"{seconds / 60d:0.#} min");
    }

    private static string EstimateLabel(VideoWaitEstimate? estimate,bool perShot = false)
    {
        if (estimate == null) return "";
        var time = EstimateTime(estimate.Median);
        return perShot ? Pick($"首镜约 {time}（同类 {estimate.Count} 次）",$"Shot 1 ~{time} ({estimate.Count} similar runs)")
            : Pick($"约 {time}（同类 {estimate.Count} 次）",$"~{time} ({estimate.Count} similar runs)");
    }
}
