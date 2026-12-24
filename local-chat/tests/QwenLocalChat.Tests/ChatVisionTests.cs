using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatVisionTests
{
    // Opaque 1x1 PNG. The production decoder is exercised with full-size images on a private desktop.
    private const string Pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private sealed class TextCounter : IPromptTokenCounter
    {
        public Task<int> CountAsync(IReadOnlyList<ChatMessage> messages, CancellationToken cancellationToken = default)
            => Task.FromResult(messages.Sum(m => m.Content.Length));
    }

    public static void Wire()
    {
        var option = new ChatGenerationOptions("local", 0, 120, false, TimeSpan.FromSeconds(8))
            { Images = [Convert.FromBase64String(Pixel)] };
        ChatMessage[] turn = [new("user", "上一轮"), new("assistant", "好"), new("user", "请看图")];
        foreach (var stream in new[] { true, false })
        {
            var body = JsonSerializer.SerializeToElement((option with { Stream = stream }).ToRequestBody(turn));
            var msgs = body.GetProperty("messages");
            var parts = msgs[2].GetProperty("content");
            Check(msgs[0].GetProperty("content").GetString() == "上一轮"
                && parts[0].GetProperty("type").GetString() == "image_url"
                && parts[0].GetProperty("image_url").GetProperty("url").GetString() == "data:image/png;base64," + Pixel
                && parts[1].GetProperty("text").GetString() == "请看图",
                "Images must accompany the final user turn in both modes.");
        }
        Check(!JsonSerializer.Serialize(option).Contains(Pixel), "Do not serialize pixels into saved options.");
        // Fitting a long text attachment repeatedly must not encode the same image again.
        var raw = new byte[256 * 1024];
        var batch = option with { Images = [raw] };
        _ = batch.ToRequestBody(turn);
        var start = GC.GetAllocatedBytesForCurrentThread();
        for (int i = 0; i < 8; i++) _ = batch.ToRequestBody(turn);
        Check(GC.GetAllocatedBytesForCurrentThread() - start < raw.Length,
            "Repeated fits should reuse encoded PNGs, not allocate one data URL per probe.");
        var replacement = batch with { Images = [Convert.FromBase64String(Pixel)] };
        Check(JsonSerializer.SerializeToElement(option.WithImagesFrom(replacement).ToRequestBody(turn)).GetProperty("messages")[2]
                .GetProperty("content")[0].GetProperty("image_url").GetProperty("url").GetString() == "data:image/png;base64,"+Pixel,
            "Changing images must invalidate the previous frame.");
        var handler = new CountHandler();
        using var http = new HttpClient(handler);
        using var client = new QwenChatClient(new Uri("http://127.0.0.1:10002/v1/chat/completions"), http);
        var count = client.ForTemplate(option).CountAsync(turn).GetAwaiter().GetResult();
        Check(count == 814 && handler.Requests == 1, "Use the server's actual multimodal token count.");
        using var blocked = new QwenChatClient(new Uri("https://example.invalid/v1/chat/completions"), http);
        try
        {
            blocked.CompleteWithDetailsAsync(turn, option).GetAwaiter().GetResult();
            throw new Exception("Vision must not post to a non-local host.");
        }
        catch (InvalidOperationException) { Check(handler.Requests == 1, "Reject remote images before HTTP."); }
    }

    private sealed class CountHandler : HttpMessageHandler
    {
        public int Requests;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Requests++;
            Check(request.RequestUri!.AbsolutePath == "/v1/chat/completions/input_tokens", "Count visual tokens.");
            using var doc = JsonDocument.Parse(await request.Content!.ReadAsStringAsync(token));
            var image = doc.RootElement.GetProperty("messages")[2].GetProperty("content")[0];
            Check(image.GetProperty("image_url").GetProperty("url").GetString() == "data:image/png;base64," + Pixel,
                "Count the same image that generation will use.");
            return new HttpResponseMessage(System.Net.HttpStatusCode.OK)
                { Content = new StringContent("{\"input_tokens\":814}") };
        }
    }

    public static void FitImage()
    {
        var path = Path.Combine(Path.GetTempPath(), $"local-ai-image-{Guid.NewGuid():N}.png");
        try
        {
            File.WriteAllBytes(path, Convert.FromBase64String(Pixel));
            var files = ChatAttachmentComposer.Load([path],
                ChatAttachmentPolicy.SafeDefaults with { AllowImage = true }).Attachments;
            var result = ChatAttachmentContextFitter.FitAttachmentsAsync([], "", files, 1024, new TextCounter())
                .GetAwaiter().GetResult();
            Check(result.Message.Length > 0 && result.Sources is not null,
                "Budget fitting must not drop the default image question or source label.");
            Check(result.Sources!.ImageNames!.Single() == Path.GetFileName(path), "Retain the label only.");
        }
        finally { File.Delete(path); }
    }

    public static void ImageTurn()
    {
        var dir = Directory.CreateTempSubdirectory("local-ai-vision-test-");
        try
        {
            var path = Path.Combine(dir.FullName, "场景 1.png");
            var note = Path.Combine(dir.FullName, "提示.txt");
            File.WriteAllBytes(path, Convert.FromBase64String(Pixel));
            File.WriteAllText(note, "请留意右侧。");
            var policy = ChatAttachmentPolicy.SafeDefaults with { AllowImage = true };
            var loaded = ChatAttachmentComposer.Load([path, note], policy);
            Check(loaded.Readable.Count == 2 && loaded.Errors.Count == 0,
                "A selected PNG must be readable alongside notes when the vision profile allows images.");
            var turn = new ChatTurnInput("选中了哪一项？", loaded.Attachments);
            Check(!turn.Missing && turn.Visible.Contains("场景 1.png"), "An image must appear as ready to send.");
            var text = turn.Build(out var map);
            Check(text.Contains("请留意右侧。") && !text.Contains(Pixel) && !text.Contains(dir.FullName),
                "Text and file labels must be separate from private pixel data.");
            Check(!string.IsNullOrWhiteSpace(new ChatTurnInput("", [loaded.Attachments[0]]).ModelText),
                "An image alone must yield a usable question.");
            var saved = JsonSerializer.Serialize(map);
            Check(!saved.Contains(Pixel) && !saved.Contains("local-ai-vision-test-"), "Persist no image or local path.");
            var restored = ChatTurnInput.Restore(turn.Visible, new ChatMessage("user", text)
            {
                Sources = JsonSerializer.Deserialize<ChatSourceMap>(saved)
            });
            Check(restored.Missing && restored.Files.Any(f => f.Kind == ChatAttachmentKind.Image)
                && restored.Files.Any(f => f.TextContent == "请留意右侧。"),
                "Editing history must require the image again while preserving the text.");
            File.WriteAllText(path, "not an image");
            Check(ChatAttachmentComposer.Load([path], policy).Errors.Count == 1, "A disguised text file is not an image.");
            Check(ChatAttachmentComposer.Load([path], ChatAttachmentPolicy.SafeDefaults).Readable.Count == 0,
                "No image attachment without permission.");
        }
        finally { dir.Delete(true); }
    }
}
