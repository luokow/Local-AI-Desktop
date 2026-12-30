using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>Revise only the picture block. Timing, sound, references and the accepted take stay intact.</summary>
public static class VideoShotRevision
{
    private static readonly Regex Substitution = new(
        @"^(?:请|帮我|这版|把|将|\s)*(?<before>[^，。；,\n<>]{1,32}?)(?:改成|换成|改为)(?<after>[^，。；,\n<>]{1,64})[。！.!]?$|^(?:change|replace)\s+(?<before>[^<>\n]{1,64}?)\s+(?:to|with)\s+(?<after>[^<>\n]{1,64})$",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(100));

    public static string Apply(string prompt, string request)
    {
        var instruction = request.Trim();
        if (instruction.Length == 0) return prompt;
        var range = VideoPromptComposer.PictureRange(prompt);
        var block = prompt[range];
        var picture = block.Trim();
        if (picture.Length == 0) return prompt;
        var offset = range.Start.Value + block.Length - block.TrimStart().Length;
        var replacement = Substitution.Match(instruction);
        var oldValue = replacement.Groups["before"].Value.Trim();
        var newValue = replacement.Groups["after"].Value.Trim();
        var at = oldValue.Length > 0 ? picture.IndexOf(oldValue, StringComparison.OrdinalIgnoreCase) : -1;
        string revised;
        if (at >= 0 && newValue.Length > 0 && !oldValue.Any(char.IsDigit)
            && picture.IndexOf(oldValue, at + oldValue.Length, StringComparison.OrdinalIgnoreCase) < 0)
            revised = picture[..at] + newValue + picture[(at + oldValue.Length)..];
        else
            revised = picture + "\n" + (instruction.Any(c => c >= '\u4e00' && c <= '\u9fff')
                ? "本次画面要求优先，其他内容保持不变。" : "Keep the rest of the scene. Prioritize this change. ")
                + instruction.ReplaceLineEndings(" ");
        return prompt[..offset] + revised + prompt[(offset + picture.Length)..];
    }
}
