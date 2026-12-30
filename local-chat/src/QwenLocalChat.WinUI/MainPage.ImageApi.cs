using System.Diagnostics;
using System.Security.Cryptography;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private sealed record ImageApiApproval(ChatApiProfile Target, PreparedImage Request, int Count, int Width, int Height)
    {
        public bool Applies(string? scope, ImagePlan plan, string prompt, int count, ImageGenerationSettings settings)
        {
            var actual = plan.Prepare(prompt);
            return scope == Target.ScopeId && Count == count && Width == settings.Width && Height == settings.Height
                && actual.Prompt == Request.Prompt && actual.Input?.Area == null
                && actual.Input?.SourceId == Request.Input?.SourceId
                && (actual.Input?.References ?? []).SequenceEqual(Request.Input?.References ?? []);
        }
    }

    private async Task<ImageApiApproval?> ConfirmImageApiAsync(ImageSession draft, string scope)
    {
        var profile = ApiStore(WorkspaceKind.Image).Require(scope);
        var prepared = draft.DraftPlan.Prepare(ImagePrompt.Text);
        if (prepared.Input?.Area != null) throw new InvalidOperationException(Pick(
            "局部修正需要本机保护选区外的像素。请切回本机，或取消选区再整图重画。",
            "Local edits preserve pixels outside the mask. Use local generation or remove the selection to redraw."));
        var size = draft.DraftSettings;
        var approval = new ImageApiApproval(profile, prepared, draft.DraftCount, size.Width, size.Height);
        var url = prepared.Input == null ? profile.Endpoint : new Uri(profile.Endpoint, "edits");
        var detail = $"{profile.ServiceName}  {profile.Model}\n{url.AbsoluteUri}\n\n" +
            Pick($"{ImageSizeText(size)}，共 {approval.Count} 次请求。服务商可能逐张收费。停止等待不一定能撤销计费。",
                 $"{ImageSizeText(size)}, {approval.Count} request(s). Each image may be billed even if you stop waiting.") +
            (prepared.Input == null ? "" : "\n" + Pick("发送参考图　", "Image uploads  ") + string.Join("  ", prepared.Labels)) +
            "\n\n" + prepared.Prompt;
        if (!await WorkspaceConfirmation.AskAsync(this, "ImageApiSend", Pick("发送给生图服务？","Send to image service?"),
            detail, Pick("发送并生成","Send and generate"))) return null;
        if (!OwnsImage(draft) || _runningImage != null || !approval.Applies(draft.ApiScopeId, draft.DraftPlan,
            ImagePrompt.Text, draft.DraftCount, draft.DraftSettings)) return null;
        _ = ApiStore(WorkspaceKind.Image).Open(profile);
        return approval;
    }

    private async Task<ImageResult> RunImageApiAsync(ImageSession task, ImageApiApproval approval, CancellationToken token)
    {
        if (!approval.Applies(task.ApiScopeId, task.Plan, task.Prompt, task.BatchSize, task.Settings))
            throw new InvalidOperationException(Pick("稿件已变，请重新确认。","Draft changed. Check it again."));
        var path = _imageStore!.Output(task.Id);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        if (File.Exists(path)) throw new IOException(Pick("文件已存在，请另起一稿。","File already exists. Start a new draft."));
        var refs = new List<byte[]>();
        var remaining = 50_000_000;
        if (approval.Request.Input is { } input)
        {
            foreach (var hash in input.References)
            {
                var origin = refs.Count == 0 && input.SourceId != null
                    ? _imageStore.Output(input.SourceId) : _imageStore.AssetPath(hash);
                using var file = File.OpenRead(origin);
                if (file.Length > remaining) throw new InvalidDataException(Pick(
                    "参考图合计超过 50 MB，请先缩小图片。","Reference images exceed 50 MB. Use smaller images."));
                var bytes = new byte[(int)file.Length];
                await file.ReadExactlyAsync(bytes, token);
                if (!hash.Equals(Convert.ToHexString(SHA256.HashData(bytes)), StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException(Pick("参考图已变动，请重新选择。","A reference changed. Choose it again."));
                refs.Add(bytes);
                remaining -= bytes.Length;
            }
        }
        token.ThrowIfCancellationRequested();
        var connection = ApiStore(WorkspaceKind.Image).Open(approval.Target);
        var timer = Stopwatch.StartNew();
        task.ApiReceipt = "API  " + ApiLabel(approval.Target);
        var png = await MediaApiClient.ImageAsync(connection, approval.Request.Prompt, task.Settings, refs, token);
        var part = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            await File.WriteAllBytesAsync(part, png, token);
            var file = await ImageGenerationClient.VerifyAsync(part, null, task.Settings) ?? throw new InvalidDataException(Pick(
                "未收到匹配尺寸的完整 PNG，请先在服务商处核对本次结果。", "Expected a complete PNG of the requested size. Check the provider before retrying."));
            token.ThrowIfCancellationRequested();
            File.Move(part, path);
            return new ImageResult(-1, timer.Elapsed.TotalSeconds, file.Digest, file.Length, file.ModifiedTicks);
        }
        finally { File.Delete(part); }
    }
}
