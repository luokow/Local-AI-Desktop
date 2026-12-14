using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Web.WebView2.Core;
using QwenLocalChat.Core;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private WebView2? _workflowBrowser;
    private string _editorWorkflowName = "";

    private void CloseWorkflowCanvas()
    {
        var browser = _workflowBrowser;
        _workflowBrowser = null;
        WorkflowReadGraph.Visibility = Visibility.Collapsed;
        WorkflowCanvasHost.Visibility = Visibility.Collapsed;
        if (browser == null) return;
        WorkflowCanvasHost.Children.Remove(browser);
        browser.Close();
    }

    private async void WorkflowEdit_Click(object sender, RoutedEventArgs e)
    {
        bool clip = ReferenceEquals(sender, WorkflowViewVersion);
        await RunWorkflowActionAsync(L("正在打开本机 ComfyUI，仅编辑连线…", "Opening local ComfyUI for editing only…"), async token =>
        {
            var profile = CurrentProfile;
            var service = profile.Service.BaseUri;
            if (!service.IsLoopback || service.Scheme != "http" || HasPendingWork)
                throw new InvalidOperationException(L("请等本机视频队列空闲后再编辑连线。", "Wait for the local video queue to be idle."));
            var session = ActiveSession;
            var path = WorkflowFile(profile);
            JsonObject graph;
            var settings = _importCandidate?.Apply(ReadJobOverrides()).ApplyTo(CurrentSettings) ?? ReadJobOverrides().ApplyTo(CurrentSettings);
            var media = ReadMediaInputs();
            var words = DescribeShot().Prompt;
            var version = session.SelectedVersion;
            if (clip)
            {
                var source = version == null ? null : session.GenerationFor(version);
                if (source?.OutputSha256 is not { Length: 64 } expected ||
                    !string.Equals(expected, await VideoVersionFiles.DigestAsync(source.OutputPath), StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException(L("无法核对原成片，请先在视频页沿用这一版。", "Verify this clip with Reuse first."));
                string? raw = await VideoLegacyTake.ReadEmbeddedGraphAsync(profile, source.OutputPath, token);
                if (string.IsNullOrWhiteSpace(raw) || VideoWorkflowImport.Inspect(raw, "H3", profile, path).Template == null)
                    throw new InvalidDataException(L("此成片没有可安全打开的 H3 连线。", "No supported H3 graph found in this clip."));
                graph = JsonNode.Parse(raw)!.AsObject();
                _editorWorkflowName = source.Request?.Settings.Workflow?.Name ?? L("成片工作流", "Clip workflow");
            }
            else
            {
                var problems = media.Validate(profile.EffectiveMedia);
                if (problems.Count > 0) throw new InvalidDataException(problems[0]);
                settings.Workflow?.Verify(profile, path);
                _editorWorkflowName = settings.Workflow?.Name ?? L("我的工作流", "My workflow");
                graph = new();
            }
            token.ThrowIfCancellationRequested();
            await StartModelAsync(token);
            token.ThrowIfCancellationRequested();
            if (!IsViewingSession(session.Id) || profile != CurrentProfile) return;
            if (!clip)
            {
                graph = await _client!.BuildGraphObjectAsync(new(
                    string.IsNullOrWhiteSpace(words) ? "[Shot 1]" : words, settings, media), cancellationToken: token);
                _client.TakeResolvedSeed(graph);
                if (string.IsNullOrWhiteSpace(words)) graph["5"]!["inputs"]!["prompt"] = "";
            }
            token.ThrowIfCancellationRequested();
            await OpenWorkflowCanvasAsync(service, VideoWorkflowImport.ForEditor(graph), clip, token);
        });
    }

    private async Task OpenWorkflowCanvasAsync(Uri service, JsonObject graph, bool clip, CancellationToken token)
    {
        WorkflowTitle.Text = clip ? L("成片连线 · ComfyUI", "Clip graph · ComfyUI") : L("草稿连线 · ComfyUI", "Draft graph · ComfyUI");
        WorkflowClose.Content = L("返回", "Back");
        WorkflowOverview.Visibility = Visibility.Collapsed;
        WorkflowCanvasHost.Visibility = Visibility.Visible;
        var browser = _workflowBrowser = new WebView2();
        WorkflowCanvasHost.Children.Add(browser);
        var options = new CoreWebView2EnvironmentOptions
        {
            AdditionalBrowserArguments = "--disable-background-networking --disable-component-update --disable-sync"
        };
        var environment = await CoreWebView2Environment.CreateWithOptionsAsync(null, Path.Combine(_workflowData, "workflow-editor"), options);
        token.ThrowIfCancellationRequested();
        var controller = environment.CreateCoreWebView2ControllerOptions();
        controller.IsInPrivateModeEnabled = true;
        await browser.EnsureCoreWebView2Async(environment, controller);
        token.ThrowIfCancellationRequested();
        var core = browser.CoreWebView2;
        core.Settings.AreDevToolsEnabled = false;
        core.Settings.AreDefaultContextMenusEnabled = false;
        core.Settings.IsWebMessageEnabled = false;
        core.Settings.IsPasswordAutosaveEnabled = false;
        core.Settings.IsGeneralAutofillEnabled = false;
        bool Local(string url) => Uri.TryCreate(url, UriKind.Absolute, out var u) && u.Scheme == "http"
            && u.Host == service.Host && u.Port == service.Port;
        core.NavigationStarting += (_, args) => args.Cancel = !Local(args.Uri);
        core.NewWindowRequested += (_, args) => args.Handled = true;
        core.DownloadStarting += (_, args) => args.Cancel = true;
        core.PermissionRequested += (_, args) => args.State = CoreWebView2PermissionState.Deny;
        core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
        core.WebResourceRequested += (_, args) =>
        {
            var r = args.Request;
            if (r.Uri.StartsWith("data:", StringComparison.OrdinalIgnoreCase) || r.Uri.StartsWith("blob:", StringComparison.OrdinalIgnoreCase)) return;
            if (Local(r.Uri) && r.Method is "GET" or "HEAD") return;
            // Even ComfyUI's built-in queue/save controls must not submit a render or change server files here.
            args.Response = environment.CreateWebResourceResponse(null, 403, "Local editor only", "Content-Type: text/plain");
        };
        // An explicit empty template tells the local frontend an external graph is coming.
        // It avoids the first-run gallery without choosing a template or changing server settings.
        core.Navigate(new UriBuilder(service) { Query = "template=" }.Uri.AbsoluteUri);
        await WaitForCanvasAsync(core, "Boolean(window.app?.rootGraph && window.app?.canvas && window.app?.loadApiJson)", token);
        // JSON is a literal produced by System.Text.Json, never evaluated as code from a workflow file.
        var init = """
            (() => {
              const app = window.app;
              app.queuePrompt = async () => { throw new Error("Start rendering in Local AI"); };
              // A reused tab title lets the frontend restore the previous shot over a new draft.
              app.loadApiJson(__GRAPH__, "Local AI " + crypto.randomUUID().slice(0, 8));
              return app.rootGraph._nodes?.length ?? 0;
            })()
            """.Replace("__GRAPH__", graph.ToJsonString(), StringComparison.Ordinal);
        var count = await core.ExecuteScriptAsync(init);
        if (!int.TryParse(count, out var loaded) || loaded != graph.Count)
            throw new InvalidOperationException(L("连线未完整载入，请检查 ComfyUI 节点。", "Incomplete graph. Check local ComfyUI nodes."));
        token.ThrowIfCancellationRequested();
        // Let ComfyUI finish opening its temporary tab before checking the actual live widgets.
        await core.ExecuteScriptAsync("window.__localAiSettled=false; requestAnimationFrame(()=>requestAnimationFrame(()=>window.__localAiSettled=true))");
        await WaitForCanvasAsync(core, "window.__localAiSettled === true", token);
        await core.ExecuteScriptAsync("""
            (() => {
              const app = window.app;
              if (app.extensionManager?.focusMode === false) app.extensionManager.toggleFocusMode?.();
              // Keep node names visible at overview scale in this temporary canvas.
              if ("min_font_size_for_lod" in app.canvas) app.canvas.min_font_size_for_lod = 0;
              if (app.extensionManager?.command?.execute) {
                Promise.resolve(app.extensionManager.command.execute("Comfy.Canvas.FitView")).then(() => {
                  const ds = app.canvas.ds;
                  // Leave a margin around the graph and use more of the available space on narrow windows.
                  if (ds && ds.scale < 0.65 && ds.scale > 0.14) ds.changeDeltaScale?.(1.16);
                  app.canvas.setDirty?.(true, true);
                });
              } else {
                app.canvas.fitView?.();
              }
            })()
            """);
        var current = await ReadCanvasAsync(core, token);
        if (VideoWorkflowImport.ChangedEditorInput(graph, current) is { } difference)
            throw new InvalidDataException(L("连线与拍摄要求不一致，未打开。", "Graph differs from the selected shot. ") + difference);
        int links = current.Sum(k => k.Value?["inputs"]?.AsObject().Count(x => x.Value is JsonArray) ?? 0);
        WorkflowReadGraph.Visibility = Visibility.Visible;
        ShowWorkflowMessage(L($"{loaded} 个节点 · {links} 条连线。滚轮缩放，拖动空白处平移。读取后可保存模板。",
            $"{loaded} nodes · {links} links. Scroll to zoom, drag the background to pan. Read the graph to save a template."));
    }

    private static async Task WaitForCanvasAsync(CoreWebView2 core, string check, CancellationToken token)
    {
        var deadline = DateTime.UtcNow.AddSeconds(50);
        while (DateTime.UtcNow < deadline)
        {
            token.ThrowIfCancellationRequested();
            if (await core.ExecuteScriptAsync(check) == "true") return;
            await Task.Delay(240, token);
        }
        throw new TimeoutException(L("ComfyUI 编辑器未就绪，请检查前端版本和本机服务。", "The local ComfyUI editor is not ready."));
    }

    private static async Task<JsonObject> ReadCanvasAsync(CoreWebView2 core, CancellationToken token)
    {
        await core.ExecuteScriptAsync("""
            (() => {
              delete window.__localAiResult;
              Promise.resolve(window.app.graphToPrompt()).then(
                 x => { window.__localAiResult = x.output; }, () => { window.__localAiResult = null; });
            })()
            """);
        await WaitForCanvasAsync(core, "window.__localAiResult !== undefined", token);
        var json = await core.ExecuteScriptAsync("window.__localAiResult");
        if (json.Length <= VideoWorkflowImport.MaxBytes && JsonNode.Parse(json) is JsonObject output) return output;
        throw new InvalidDataException(L("无法读取完整连线。", "Could not read the complete graph."));
    }

    private async void WorkflowReadGraph_Click(object sender, RoutedEventArgs e)
    {
        if (_workflowBrowser?.CoreWebView2 is not { } core) return;
        await RunWorkflowActionAsync(L("正在核对修改后的连线…", "Checking edited graph…"), async token =>
        {
            var graph = await ReadCanvasAsync(core, token);
            await InspectWorkflowAsync(graph.ToJsonString(), _editorWorkflowName, token);
        });
    }
}
