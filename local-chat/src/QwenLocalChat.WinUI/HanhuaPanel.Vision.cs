using System.Diagnostics;
using System.Text.Json;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    internal Func<ModelServiceConfig?>? VisionConfig { get; set; }

    // The child only needs the alias, local port and a cache identity. It never selects a server.
    private string CurrentVision() => _settings is null ? "off" : HanhuaVision.Describe(_settings(), VisionConfig?.Invoke());

    private async Task RunReviewAsync(ProcessStartInfo start, string session, HanhuaJob? album, HanhuaEngine engine)
    {
        var descriptor = CurrentVision();
        start.Environment[HanhuaVision.EnvironmentKey] = descriptor;
        start.Environment[HanhuaVision.StoryEnvironmentKey] = album is null ? "1" : "0";
        using var ui = new ReviewSession(start);
        using var process = Process.Start(start)
            ?? throw new InvalidOperationException(UiLanguage.Pick("无法打开复核。", "Cannot open review."));
        var stderr = process.StandardError.ReadToEndAsync();
        var review = ui.RunAsync(process);
        var ownsRenderer = false;
        CancellationTokenSource? startToken = null;
        Task pending = Task.CompletedTask;

        void ReleaseRenderer()
        {
            if (!ownsRenderer) return;
            _reviewRendering = ownsRenderer = false;
            GpuNeedChanged?.Invoke(this, new(HanhuaGpuNeed.None, null));
            UpdateButtons();
        }

        async Task PrepareAsync(HanhuaGpuNeed need, CancellationToken token)
        {
            var vision = need == HanhuaGpuNeed.Qwen;
            var lease = HanhuaVision.NeedsReviewLease(need, album is not null);
            var response = "busy";
            if (vision && (descriptor == "off" || descriptor != CurrentVision()))
                response = "changed";
            else if (!lease && engine != HanhuaEngine.LocalQwen)
                response = "ready";
            else if (_prepareGpu is not null && !IsBusy && !_managingGame && (!_reviewRendering || ownsRenderer)
                && HanhuaArbitration.RefuseHanhua(_chatBusy?.Invoke() == true, _videoBusy?.Invoke() == true) is null)
            {
                try
                {
                    if (lease)
                    {
                        _reviewRendering = ownsRenderer = true;
                        var message = need switch
                        {
                            HanhuaGpuNeed.Story => UiLanguage.Pick("正在本机审校剧情", "Reviewing dialogue locally"),
                            HanhuaGpuNeed.Qwen => UiLanguage.Pick("正在本机看图复核", "Reviewing image locally"),
                            HanhuaGpuNeed.Mit => UiLanguage.Pick("正在重绘图片", "Rendering image"),
                            _ => UiLanguage.Pick("正在重译选中气泡", "Translating bubble"),
                        };
                        GpuNeedChanged?.Invoke(this, new(need, message));
                        UpdateButtons();
                    }
                    await _prepareGpu(need, token);
                    token.ThrowIfCancellationRequested();
                    response = vision && descriptor != CurrentVision() ? "changed" : "ready";
                }
                catch (OperationCanceledException) when (token.IsCancellationRequested) { }
                catch (Exception ex) { if (session == _sessions.Active.Id) SetIdleStatus(ex.Message); }
                if (response != "ready") ReleaseRenderer();
            }
            if (!process.HasExited) await process.StandardInput.WriteLineAsync(response);
        }

        try
        {
            while (await process.StandardOutput.ReadLineAsync() is { } line)
            {
                if (!line.StartsWith('{')) continue;
                string? message;
                try
                {
                    using var request = JsonDocument.Parse(line);
                    if (!request.RootElement.TryGetProperty("type", out var type) || type.ValueKind != JsonValueKind.String) continue;
                    message = type.GetString();
                }
                catch (JsonException) { continue; }
                if (message == "cancel_vision")
                {
                    startToken?.Cancel();
                    continue;
                }
                await pending;
                if (message == "render_done") { ReleaseRenderer(); continue; }
                if (message == "image_saved" && album is not null)
                {
                    if (_sessions.Active.Id == session && DisplayedJob()?.Id == album.Id) await ShowPreviewAsync(album);
                    continue;
                }
                if (message == "prepare_vision" || (message == "prepare_story" && album is null))
                {
                    // Keep reading while a cold start is in progress so Cancel still works.
                    startToken?.Dispose();
                    startToken = new CancellationTokenSource();
                    pending = PrepareAsync(message == "prepare_story" ? HanhuaGpuNeed.Story : HanhuaGpuNeed.Qwen, startToken.Token);
                }
                else if (message == "prepare_mit" && album is not null)
                    await PrepareAsync(HanhuaGpuNeed.Mit, CancellationToken.None);
                else if (message == "prepare_model")
                    await PrepareAsync(HanhuaGpuNeed.GalTransl, CancellationToken.None);
            }
            await process.WaitForExitAsync();
            await review;
            var error = (await stderr).Trim();
            if (session == _sessions.Active.Id && !ViewingRunning && process.ExitCode != 0)
                SetIdleStatus(error.Length > 0 ? error.Split('\n')[^1] : UiLanguage.Pick("复核未能打开，请检查工具包。", "Check the translation pack before retrying."));
        }
        finally
        {
            startToken?.Cancel();
            try { await pending; }
            finally { startToken?.Dispose(); ReleaseRenderer(); }
        }
    }
}
