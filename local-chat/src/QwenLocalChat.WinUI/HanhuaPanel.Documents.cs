using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    internal Func<bool>? SaveDocumentDraft { get; set; }
    private CancellationTokenSource? _documentStop;
    private Task? _documentWork;

    internal void ConfigureDocuments(Action open)
    {
        if (HanhuaMoreButton.Flyout is not MenuFlyout menu) return;
        var item = new MenuFlyoutItem { Text = UiLanguage.Pick("文档翻译…", "Document translation…") };
        AutomationProperties.SetAutomationId(item, "HanhuaDocumentTranslation");
        item.Click += (_, _) => DispatcherQueue.TryEnqueue(() => open());
        menu.Items.Insert(0, item);
        UpdateTaskMenuLayout();
    }

    internal bool CanTranslateDocument => !_shuttingDown && _prepareGpu != null && !IsBusy && !HasQueuedWork &&
        !_managingGame && HanhuaArbitration.RefuseHanhua(_chatBusy?.Invoke() == true, _videoBusy?.Invoke() == true) == null;

    internal async Task RunDocumentAsync(Func<CancellationToken, Task> translate, CancellationTokenSource stop)
    {
        if (!CanTranslateDocument) throw new InvalidOperationException();
        _documentStop = stop;
        try
        {
            GpuNeedChanged?.Invoke(this, new(HanhuaGpuNeed.GalTransl, null));
            _documentWork = PrepareAndRunAsync();
            await _documentWork;
        }
        finally
        {
            _documentWork = null;
            _documentStop = null;
            GpuNeedChanged?.Invoke(this, new(HanhuaGpuNeed.None, null));
        }

        async Task PrepareAndRunAsync()
        {
            try
            {
                await _prepareGpu!(HanhuaGpuNeed.GalTransl, stop.Token);
                stop.Token.ThrowIfCancellationRequested();
                await translate(stop.Token);
            }
            finally
            {
                if (stop.IsCancellationRequested && _releaseCancelledFillModel != null)
                    await _releaseCancelledFillModel();
            }
        }
    }

    private async Task StopDocumentAsync()
    {
        if (_documentWork is not { } pending) return;
        _documentStop?.Cancel();
        try { await pending; }
        catch (Exception) { /* The editor owns the error and the per-position receipt. */ }
    }
}
