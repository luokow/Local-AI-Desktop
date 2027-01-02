namespace QwenLocalChat.Core;

// The Windows picker may reserve a new destination with an empty file.
// Never replace an older file. Check size and creation time on the same exclusive handle.
internal static class PickedFile
{
    public static async Task PublishNewAsync(string temporary, string target, DateTime pickerOpenedUtc,
        CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        if (!File.Exists(target))
        {
            File.Move(temporary, target);
            return;
        }
        if (File.GetAttributes(target).HasFlag(FileAttributes.ReparsePoint))
            throw new IOException("请选择一个新文件名。");
        await using var slot = new FileStream(target, FileMode.Open, FileAccess.Write, FileShare.None, 81920, true);
        if (slot.Length != 0 || File.GetCreationTimeUtc(slot.SafeFileHandle) < pickerOpenedUtc)
            throw new IOException("该文件已存在，请另存。");
        await using var source = File.OpenRead(temporary);
        try
        {
            await source.CopyToAsync(slot, token).ConfigureAwait(false);
            await slot.FlushAsync(token).ConfigureAwait(false);
        }
        catch
        {
            slot.SetLength(0);
            throw;
        }
    }
}
