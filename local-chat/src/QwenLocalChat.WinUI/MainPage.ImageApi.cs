using System.Diagnostics;
using System.Security.Cryptography;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private sealed record ImageApiApproval(ChatApiProfile Target, PreparedImage Request, int Count, int Width, int Height, string? Quality, bool AsNewRequest)
    {
        public bool Applies(string? scope, ImagePlan plan, string prompt, int count, ImageGenerationSettings settings)
        {
            var actual = plan.Prepare(prompt);
            return scope == Target.ScopeId && Count == count && Width == settings.Width && Height == settings.Height
                && actual.Prompt == Request.Prompt && Equals(actual.Input?.Area, Request.Input?.Area)
                && actual.Input?.SourceId == Request.Input?.SourceId
                && (actual.Input?.References ?? []).SequenceEqual(Request.Input?.References ?? []);
        }
    }

    private async Task<ImageApiApproval?> ConfirmImageApiAsync(ImageSession draft, string scope)
    {
        var separate = draft.NeedsNewImageRequest;
        _images!.ValidateApiContinuation(draft, separate);
        var profile = ApiStore(WorkspaceKind.Image).Require(scope);
        var prepared = draft.DraftPlan.Prepare(ImagePrompt.Text);
        if (prepared.Input?.Area != null && draft.DraftPlan.Canvas is { } original)
        {
            var source = (await RepairSourceAsync(original)).Settings;
            if (source.Width != draft.DraftSettings.Width || source.Height != draft.DraftSettings.Height)
                throw new InvalidOperationException(Pick("局部修正须保留原图尺寸。", "A local edit must retain the original dimensions."));
        }
        var size = draft.DraftSettings;
        if (ImageApiSizeRules.Validate(profile, size, draft.DraftApiQuality) is { } invalid)
            throw new InvalidOperationException(invalid == "size"
                ? Pick("所选尺寸不符合此 OpenAI 模型要求，请调整参数。", "This size is not supported by the selected OpenAI model.")
                : Pick("所选质量不受此 OpenAI 模型支持，请调整参数。", "This quality is not supported by the selected OpenAI model."));
        var approval = new ImageApiApproval(profile, prepared, draft.DraftCount, size.Width, size.Height, draft.DraftApiQuality, separate);
        var url = prepared.Input == null ? profile.Endpoint : new Uri(profile.Endpoint, "edits");
        var prior = draft.ApiOutcome switch
        {
            ImageApiOutcome.Rejected => Pick($"上一请求被拒绝（HTTP {draft.ApiRejectionStatus}）。请先核对原因。继续将提交新请求。\n\n",
                $"The previous request was rejected (HTTP {draft.ApiRejectionStatus}). Check the cause first. Continuing sends a new request.\n\n"),
            ImageApiOutcome.Unknown => Pick("上一请求结果未知，可能已计费。请先核对服务商记录。继续将提交新请求。\n\n",
                "The previous request has an unknown outcome and may be billed. Check the provider first. Continuing sends a new request.\n\n"),
            ImageApiOutcome.Received => Pick("上一请求已收到响应，但未确认图片已保存。请先核对。继续将提交新请求。\n\n",
                "The previous response arrived, but the image was not confirmed saved. Check it first. Continuing sends a new request.\n\n"),
            _ => ""
        };
        if (separate)
            prior = Pick("旧副本没有这份草稿的未发张数。请先核对之前的申请。本次会按新稿提交，可能重复收费。\n\n",
                "This older copy has no confirmed unsent count for the draft. Check earlier requests first. Sending it as a new draft may incur duplicate charges.\n\n");
        var detail = $"{profile.ServiceName}  {profile.Model}\n{url.AbsoluteUri}\n\n" + prior +
            Pick($"{ImageSizeText(size)}，质量 {approval.Quality ?? "服务默认"}，最多 {approval.Count} 次请求。服务商可能逐张收费。停止等待不一定能撤销计费。",
                 $"{ImageSizeText(size)}, quality {approval.Quality ?? "provider default"}, at most {approval.Count} request(s). Each image may be billed even if you stop waiting.") +
            (prepared.Input == null ? "" : "\n" + Pick("发送参考图　", "Image uploads  ") + string.Join("  ", prepared.Labels)) +
            "\n" + Pick("尺寸与质量能否使用取决于所选服务；兼容网关的能力请自行核对。", "Size and quality depend on the selected service; verify compatibility with a gateway.") +
            (prepared.Input?.Area == null ? "" : "\n" + Pick("发送原图与透明蒙版；请确认服务支持 OpenAI 图片编辑蒙版。蒙版仅作引导，客户端在本机合成并逐像素核对保护区。",
                "Send the original and transparent mask; confirm this service supports OpenAI image edit masks. The mask is guidance; the client composites and checks protected pixels locally.")) +
            "\n\n" + prepared.Prompt;
        if (!await WorkspaceConfirmation.AskAsync(this, "ImageApiSend", Pick("发送给生图服务？","Send to image service?"),
            detail, separate ? Pick($"按新稿发送 {approval.Count} 张",$"Send {approval.Count} as new")
                : Pick("发送并生成","Send and generate"))) return null;
        if (!OwnsImage(draft) || _runningImage != null || !approval.Applies(draft.ApiScopeId, draft.DraftPlan,
            ImagePrompt.Text, draft.DraftCount, draft.DraftSettings) || draft.DraftApiQuality != approval.Quality) return null;
        _ = ApiStore(WorkspaceKind.Image).Open(profile);
        return approval;
    }

    private async Task<ImageResult> RunImageApiAsync(ImageSession task, ImageApiApproval approval, CancellationToken token)
    {
        if (!approval.Applies(task.ApiScopeId, task.Plan, task.Prompt, task.BatchSize, task.Settings) || task.ApiQuality != approval.Quality)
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
        byte[]? mask = null;
        byte[]? proofMask = null;
        if (approval.Request.Input is { Area: not null } edit)
        {
            (mask, proofMask) = await ApiEditMaskAsync(edit, task.Settings, token);
            if (mask.Length is < 45 or >= 4_000_000) throw new InvalidDataException(Pick(
                "蒙版超过服务支持的大小，尚未发送。", "The mask exceeds the supported size. Nothing was sent."));
        }
        token.ThrowIfCancellationRequested();
        var connection = ApiStore(WorkspaceKind.Image).Open(approval.Target, task.Id);
        var timer = Stopwatch.StartNew();
        task.ApiReceipt = "API  " + ApiLabel(approval.Target);
        task.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
        if (!SaveImages())
        {
            task.MarkApiDispatchBlocked();
            throw new IOException(Pick("无法保存提交记录，图片尚未发送。", "Could not save the submission record. No image was sent."));
        }
        byte[] png;
        try
        {
            png = await MediaApiClient.ImageAsync(connection, approval.Request.Prompt, task.Settings, refs, token, approval.Quality, mask);
        }
        catch (Exception error)
        {
            task.RecordApiFailure(error);
            throw;
        }
        task.ApiResponseReceivedAt = DateTimeOffset.UtcNow;
        if (!SaveImages()) throw new IOException(Pick("已收到服务响应，但未能保存记录或确认图片；请先核对服务商。",
            "The service response arrived, but the record or image was not confirmed saved. Check the provider first."));
        if (approval.Request.Input is { Area: not null } localEdit)
            return await SaveApiProtectedEditAsync(task, localEdit, proofMask!, png, path, timer.Elapsed.TotalSeconds, token);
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
