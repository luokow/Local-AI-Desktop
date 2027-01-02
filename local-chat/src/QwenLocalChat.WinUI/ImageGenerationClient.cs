using System.Diagnostics;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using Microsoft.Win32.SafeHandles;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;
using Windows.Graphics.Imaging;

namespace QwenLocalChat_WinUI;

internal static class ImageGenerationClient
{
    internal const string ModelName = "Qwen Image 2.1";
    internal static IReadOnlyList<string> SupportedModels { get; } = [ModelName];

    private static string ResolveScript(string root)
    {
        // The UI probe may only substitute its own fixture. Ordinary sessions never read
        // a command from a prompt, a saved session or the generated image directory.
        var probe = Environment.GetEnvironmentVariable("LOCAL_AI_FRAME_TEST");
        if (Environment.GetEnvironmentVariable("LOCAL_AI_IMAGE_FIXTURE") != "1")
        {
            // An explicit user-local installation, independent of imported workspace files.
            var pointer = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Local AI", "image-runtime.txt");
            if (!File.Exists(pointer)) return "";
            var folder = File.ReadAllText(pointer, Encoding.UTF8).Trim();
            if (!Path.IsPathFullyQualified(folder) || !char.IsAsciiLetter(folder[0]) || folder[1] != ':') return "";
            return Path.Combine(folder, "generate.py");
        }
        if (string.IsNullOrEmpty(probe) || !Path.IsPathFullyQualified(probe)
            || !string.Equals(Path.GetFullPath(Path.Combine(probe, "local-chat")), root, StringComparison.OrdinalIgnoreCase)
            || !string.Equals(Environment.GetEnvironmentVariable("QWEN_LOCAL_CHAT_ROOT"), root, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Invalid image probe root.");
        return Path.Combine(probe, "generate.py");
    }

    private static string ResolveLauncher()
    {
        var launcher = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Programs", "Python", "Launcher", "py.exe");
        if (!File.Exists(launcher)) launcher = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "py.exe");
        return launcher;
    }

    internal static SetupImagePaths SetupFiles(string root) =>
        new(ResolveLauncher(), ResolveScript(root), ReferenceEntry);

    private static string ReferenceEntry => Path.Combine(AppContext.BaseDirectory, "ImageHost", "reference.py");

    public static async Task<ImageResult> RunAsync(string root, PreparedImage prepared, string output, ImageGenerationSettings settings,
        IProgress<string> progress, CancellationToken token, Func<CancellationToken, Task> prepareLocalModel)
    {
        var script = ResolveScript(root);
        if (!File.Exists(script)) throw new FileNotFoundException(UiLanguage.Pick(
            "未找到本机生图程序，请检查安装目录。", "Local image generator not found. Check the installation."));
        if (File.Exists(output)) throw new IOException(UiLanguage.Pick("原图已存在，未覆盖。", "The original already exists."));
        Directory.CreateDirectory(Path.GetDirectoryName(output)!);
        var request = Path.ChangeExtension(output, ".request.json");
        var input = prepared.Input;
        var payload = new Dictionary<string, object>
        {
            ["prompt"] = prepared.Prompt, ["output"] = output, ["width"] = settings.Width, ["height"] = settings.Height,
            ["steps"] = settings.Steps, ["cfg"] = settings.Cfg, ["seed"] = settings.Seed
        };
        if (input != null) payload["conditioning"] = input;
        var bytes = JsonSerializer.SerializeToUtf8Bytes(payload, JsonSerializerOptions.Web);
        var launcher = ResolveLauncher();
        if (!File.Exists(launcher)) throw new FileNotFoundException(UiLanguage.Pick("未找到本机 Python 启动器。", "Python launcher not found."));
        var useVision = input != null && Environment.GetEnvironmentVariable("LOCAL_AI_IMAGE_FIXTURE") != "1";
        var entry = useVision ? ReferenceEntry : script;
        if (!File.Exists(entry)) throw new FileNotFoundException(UiLanguage.Pick("缺少图像参考组件。", "Image reference component missing."));
        var start = new ProcessStartInfo(launcher)
        {
            WorkingDirectory = Path.GetDirectoryName(script)!,
            UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8,
            RedirectStandardError = true, StandardErrorEncoding = Encoding.UTF8,
            ArgumentList = { "-3", "-E", "-B", "-X", "utf8", entry, "--request", request }
        };

        if (useVision)
        {
            start.ArgumentList.Add("--engine");
            start.ArgumentList.Add(Path.GetDirectoryName(script)!);
        }
        using var process = new Process { StartInfo = start };
        using var job = CreateJobObjectW(0, null);
        if (job.IsInvalid) throw new Win32Exception();
        var reply = new ImageGenerationReply(output, settings, input, Convert.ToHexStringLower(SHA256.HashData(bytes)));
        try
        {
            await File.WriteAllBytesAsync(request, bytes, token);
            // Only hand off the GPU after validating the local request and launch files.
            await prepareLocalModel(token);
            token.ThrowIfCancellationRequested();
            process.Start();
            // py.exe can take its immediate Python child down before Process.Kill
            // discovers the inference grandchild. Bind this launch to its own job.
            if (!AssignProcessToJobObject(job, process.SafeHandle))
            {
                var problem = new Win32Exception();
                if (!process.HasExited) process.Kill(entireProcessTree: true);
                throw problem;
            }
            using var cancellation = token.Register(() => TerminateJobObject(job, 1));
            // Drain diagnostics concurrently. They can be large and are not display messages.
            var diagnostics = process.StandardError.BaseStream.CopyToAsync(Stream.Null);
            while (await process.StandardOutput.ReadLineAsync() is { } line)
                if (reply.Read(line) is { Length: > 0 } message && !token.IsCancellationRequested)
                    progress.Report(message);
            await process.WaitForExitAsync();
            await diagnostics;
            token.ThrowIfCancellationRequested();
            var result = reply.Complete(process.ExitCode);
            if (input != null && result.Sha256 is not { Length: 64 })
                throw new InvalidDataException(UiLanguage.Pick("未收到图像摘要。", "Missing image digest."));
            if (result.Conditioning is { RawSha256: { } raw, MaskSha256: { } mask } &&
                (await VerifyAsync(Path.ChangeExtension(output, ".raw.png"), result with { Sha256 = raw }, settings) == null ||
                 await VerifyAsync(Path.ChangeExtension(output, ".mask.png"), result with { Sha256 = mask }, settings) == null))
                throw new InvalidDataException(UiLanguage.Pick("模型输出或选区与回执不符。", "Model output or mask failed verification."));
            var original = await VerifyAsync(output, result, settings);
            if (original == null) throw new InvalidDataException(UiLanguage.Pick(
                $"未收到与任务匹配的完整 {settings.Width} × {settings.Height} PNG 原图。",
                $"A complete {settings.Width} × {settings.Height} PNG matching this task was not received."));
            token.ThrowIfCancellationRequested();
            return result with { Sha256 = original.Digest, Length = original.Length, ModifiedTicks = original.ModifiedTicks };
        }
        finally
        {
            if (!job.IsInvalid) TerminateJobObject(job, 1);
            try { File.Delete(request); }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException) { Trace.WriteLine(error); }
        }
    }

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern SafeFileHandle CreateJobObjectW(nint attributes, string? name);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(SafeFileHandle job, SafeProcessHandle process);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool TerminateJobObject(SafeFileHandle job, uint code);

    internal sealed record VerifiedFile(string Digest, long Length, long ModifiedTicks);

    public static async Task<VerifiedFile?> VerifyAsync(string path, ImageSession task)
    {
        var file = await VerifyAsync(path, task.Result, task.Settings);
        if (file != null && (task.Local?.Sha256 ?? task.PreviewSha256) is { } seen && !seen.Equals(file.Digest, StringComparison.OrdinalIgnoreCase))
            return null;
        return file;
    }

    public static async Task<VerifiedFile?> VerifyAsync(string path, ImageResult? receipt, ImageGenerationSettings settings)
    {
        try
        {
            // WIC can display truncated PNGs. Require the final IEND as well as a full decode.
            using var file = File.OpenRead(path);
            if (file.Length < 45) return null;
            file.Seek(-12, SeekOrigin.End);
            var end = new byte[12];
            await file.ReadExactlyAsync(end);
            if (!end.AsSpan().SequenceEqual(new byte[] { 0, 0, 0, 0, 73, 69, 78, 68, 174, 66, 96, 130 })) return null;
            file.Position = 0;
            var digest = Convert.ToHexStringLower(await SHA256.HashDataAsync(file));
            if (receipt?.Sha256 is { } expected && !digest.Equals(expected, StringComparison.OrdinalIgnoreCase)) return null;
            file.Position = 0;
            using var stream = file.AsRandomAccessStream();
            var decoder = await BitmapDecoder.CreateAsync(BitmapDecoder.PngDecoderId, stream);
            if (decoder.PixelWidth != settings.Width || decoder.PixelHeight != settings.Height) return null;
            using var bitmap = await decoder.GetSoftwareBitmapAsync();
            return new(digest, file.Length, File.GetLastWriteTimeUtc(path).Ticks);
        }
        catch (Exception error) { Trace.WriteLine(error); return null; }
    }
}
