using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>Page-local, one sanitized frame. A switch invalidates even pending completions.</summary>
public sealed partial class RecentChatImage
{
    private string? _session, _turn;
    private ChatAttachment? _image;
    public long Version { get; private set; }

    public void Clear()
    {
        Version++;
        _image = null;
        _session = _turn = null;
    }

    public void Remember(long version, string session, string turn, string name, byte[] png)
    {
        if (version != Version || png.Length == 0) return;
        _session = session;
        _turn = turn;
        var fileName = Path.GetFileName(name);
        _image = new ChatAttachment(fileName, fileName, ChatAttachmentKind.Image) { ImageBytes = png };
    }

    public ChatAttachment? Find(string session, string? turn, string prompt)
    {
        if (_image is null || session != _session || turn != _turn) return null;
        var question = prompt.Trim();
        if (question.Length is 0 or > 120 || Exclusion().IsMatch(question)) return null;
        return FollowUp().IsMatch(question) ? _image : null;
    }

    [GeneratedRegex(@"[“”‘’「」『』""'\x60\n]|不用|不再|不要|不看|不必|不需要|别看|别用|别发|无需|无须|忽略|只看文|仅看文|只按文|仅按文|换个话题|新图|另一张|这句话|怎么翻译|如何翻译|这个词|(?:no|not|without|ignore|instead|another|new)\b", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Exclusion();

    [GeneratedRegex(@"^(?:那(?:么)?|还有|再看(?:看)?|请(?:再)?看(?:看)?)?\s*(?:(?:上[一面]?张|刚才的|这张|原|同一张)?(?:图(?:片)?|截图|照片|画面)(?:里|[上下左右]|中|的|还|有|呢|[，,？?])|(?:[左右][上下](?:方|角)|[左右](?:面|边|方|侧)|中间)(?:的|那|还|这个|有|写|说|是|呢|[？?]|$)|[上下](?:面|边|方|侧)(?:的|那|这个)?(?:个|行|一行|选项|按钮|图标|文字|写|有|呢|[？?]|$))|^(?:what(?:'s| is)? (?:about |in |on )?(?:the )?(?:(?:top|bottom)[ -](?:right|left)|(?:same |previous |last )?(?:image|picture|photo|screenshot))\b)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex FollowUp();
}
