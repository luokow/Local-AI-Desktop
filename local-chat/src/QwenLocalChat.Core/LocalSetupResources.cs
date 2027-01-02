using System.Runtime.InteropServices;
using System.Text;

namespace QwenLocalChat.Core;

public sealed record CacheBudget(int Layers, int Heads, int KeyWidth, int ValueWidth)
{
    // GQA, two bytes per key/value element. The launcher requests one shared pool for all slots.
    public long BytesPerToken => (long)Layers * Heads * (KeyWidth + ValueWidth) * 2;
    public static CacheBudget Example { get; } = new(32, 8, 128, 128);

    public (long SharedBytes, int EqualShare, long FullLengthBytes) Estimate(int context, int slots)
    {
        if (context is < 2048 or > 32768 || slots is < 1 or > 8) throw new ArgumentOutOfRangeException();
        return (context * BytesPerToken, context / slots, context * BytesPerToken * slots);
    }

    // Read at most the small metadata prefix. Never guess the layer layout of hybrid or recurrent models.
    internal static CacheBudget? FromModel(string first, ModelServiceConfig config)
    {
        if (config.RuntimeFlags is { Length: > 0 }) return null;
        try
        {
            using var stream = File.OpenRead(first);
            using var reader = new BinaryReader(stream, Encoding.UTF8);
            var end = Math.Min(stream.Length, 1024 * 1024);
            if (reader.ReadUInt32() != 0x46554747 || reader.ReadUInt32() is not (2 or 3)) return null;
            _ = reader.ReadUInt64();
            var count = reader.ReadUInt64();
            var fields = new Dictionary<string, int>(StringComparer.Ordinal);
            string? arch = null;
            for (ulong i = 0; i < Math.Min(count, 512UL) && stream.Position < end; i++)
            {
                var key = ReadString();
                var type = reader.ReadUInt32();
                if (type == 8 && key == "general.architecture") arch = ReadString();
                else if (type is 4 or 10)
                {
                    var n = type == 4 ? reader.ReadUInt32() : reader.ReadUInt64();
                    if (n > 0 && n <= 65536) fields[key] = (int)n;
                }
                else if (type == 8) Skip(reader.ReadUInt64());
                else if (type == 9)
                {
                    var width = Width(reader.ReadUInt32());
                    if (width == 0) break; // token string array
                    Skip(checked(reader.ReadUInt64() * width));
                }
                else
                {
                    var width = Width(type);
                    if (width == 0) return null;
                    Skip(width);
                }
            }
            if (arch is not ("llama" or "qwen2" or "qwen3")) return null;
            int Field(string key) => fields.GetValueOrDefault(arch + "." + key);
            var layers = Field("block_count");
            var kv = Field("attention.head_count_kv");
            var heads = Field("attention.head_count");
            var size = Field("embedding_length");
            if (layers is < 1 or > 256 || kv < 1 || heads < kv || heads > 512 || size == 0
                || size % heads != 0 || Field("attention.sliding_window") != 0) return null;
            var k = Field("attention.key_length");
            var v = Field("attention.value_length");
            if (k == 0) k = size / heads;
            if (v == 0) v = k;
            return k <= 1024 && v <= 1024 ? new(layers, kv, k, v) : null;

            static ulong Width(uint type) => type switch
            {
                0 or 1 or 7 => 1, 2 or 3 => 2, 4 or 5 or 6 => 4, 10 or 11 or 12 => 8, _ => 0
            };
            void Skip(ulong length)
            {
                if (length > (ulong)end || stream.Position + (long)length > end) throw new InvalidDataException();
                stream.Position += (long)length;
            }
            string ReadString()
            {
                var length = reader.ReadUInt64();
                if (length > 512 || stream.Position + (long)length > end) throw new InvalidDataException();
                return Encoding.UTF8.GetString(reader.ReadBytes((int)length));
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException or OverflowException)
        { return null; }
    }
}

public sealed record Capacity(ulong Total, ulong Free)
{
    public ulong Used => Total - Free;
    public static Capacity? Valid(ulong total, ulong free) => total > 0 && free <= total ? new(total, free) : null;
}

public sealed record LocalResources(Capacity? Ram, IReadOnlyList<Capacity?> Gpus, string Disk, Capacity? Storage)
{
    public static LocalResources Capture(string directory)
    {
        Capacity? ram = null, disk = null;
        var memory = new MemoryStatus { Length = (uint)Marshal.SizeOf<MemoryStatus>() };
        if (OperatingSystem.IsWindows() && GlobalMemoryStatusEx(ref memory))
            ram = Capacity.Valid(memory.TotalPhysical, memory.AvailablePhysical);
        try
        {
            if (OperatingSystem.IsWindows() && LocalSetup.LocalPath(directory)
                && GetDiskFreeSpaceExW(directory, out var available, out var total, out _))
                disk = Capacity.Valid(total, available);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException)
        { }
        return new(ram, GpuMemory(), Path.GetPathRoot(directory) ?? "", disk);
    }

    private static IReadOnlyList<Capacity?> GpuMemory()
    {
        if (!OperatingSystem.IsWindows()) return [];
        try
        {
            if (nvmlInit_v2() != 0) return [];
            try
            {
                if (nvmlDeviceGetCount_v2(out var count) != 0 || count > 64) return [];
                var result = new List<Capacity?>();
                for (uint i = 0; i < count; i++)
                    result.Add(nvmlDeviceGetHandleByIndex_v2(i, out var handle) == 0
                        && nvmlDeviceGetMemoryInfo(handle, out var info) == 0
                        ? Capacity.Valid(info.Total, info.Free) : null);
                return result;
            }
            finally { _ = nvmlShutdown(); }
        }
        catch (Exception ex) when (ex is DllNotFoundException or EntryPointNotFoundException or BadImageFormatException)
        { return []; }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct MemoryStatus
    {
        public uint Length, Load;
        public ulong TotalPhysical, AvailablePhysical, TotalPage, AvailablePage, TotalVirtual, AvailableVirtual, Extended;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct GpuStatus { public ulong Total, Free, Used; }

    [DllImport("kernel32.dll")]
    private static extern bool GlobalMemoryStatusEx(ref MemoryStatus value);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern bool GetDiskFreeSpaceExW(string directory, out ulong available, out ulong total, out ulong free);

    // Only the installed display driver. Never resolve a library from a workspace or PATH.
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport("nvml.dll")]
    private static extern int nvmlInit_v2();
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport("nvml.dll")]
    private static extern int nvmlShutdown();
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport("nvml.dll")]
    private static extern int nvmlDeviceGetCount_v2(out uint count);
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport("nvml.dll")]
    private static extern int nvmlDeviceGetHandleByIndex_v2(uint index, out IntPtr handle);
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport("nvml.dll")]
    private static extern int nvmlDeviceGetMemoryInfo(IntPtr handle, out GpuStatus status);
}
