using System.ComponentModel;
using System.Runtime.CompilerServices;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed class TranscriptEntry : INotifyPropertyChanged
{
    private string _text;
    private string _editText;
    private bool _isStreaming;
    private bool _isEditing;
    private ImageSource? _brandIconSource;

    public TranscriptEntry(string label, string text, Brush labelBrush, double labelFontSize, bool isStreaming = false)
    {
        Label = label;
        _text = text;
        _editText = text;
        _isStreaming = isStreaming;
        LabelBrush = labelBrush;
        LabelFontSize = labelFontSize;
        CanEdit = TranscriptPresentationPolicy.CanEdit(label);
    }

    internal string? TurnId { get; init; }
    public string Label { get; set; }
    private bool _apiInterrupted;
    public string DisplayLabel => _apiInterrupted && !_isStreaming
        ? Label + UiLanguage.Pick("  生成已停止（未完成）", "  Stopped (partial)")
        : Label;

    internal void SetApiInterrupted(bool interrupted)
    {
        if (_apiInterrupted == interrupted) return;
        _apiInterrupted = interrupted;
        OnPropertyChanged(nameof(DisplayLabel));
    }

    public string Text
    {
        get => _text;
        private set
        {
            if (_text == value) return;
            _text = value;
            OnPropertyChanged();
        }
    }
    public string EditText
    {
        get => _editText;
        set
        {
            var next = value ?? "";
            if (_editText == next) return;
            _editText = next;
            OnPropertyChanged();
        }
    }
    public Brush LabelBrush { get; set; }
    public double LabelFontSize { get; set; }
    /// <summary>Only the user's own turns receive the quiet visual anchor in the transcript.</summary>
    public HorizontalAlignment MessageAlignment => CanEdit ? HorizontalAlignment.Right : HorizontalAlignment.Stretch;
    private bool _clipped;
    public string ClipCaption => _clipped ? UiLanguage.Pick("已摘录", "Clipped") : UiLanguage.Pick("摘录", "Clip");
    public string QuoteCaption => UiLanguage.Pick("引用", "Quote");
    internal void SetClipped(bool value)
    {
        if (_clipped == value) return;
        _clipped = value;
        OnPropertyChanged(nameof(ClipCaption));
    }
    public string ClipLabel => UiLanguage.Pick("临时摘录到本对话，退出后清空", "Clip to this chat until you exit");
    public Brush MessageSurfaceBrush => CanEdit
        ? (Brush)Application.Current.Resources["UserMessageBrush"]
        : (Brush)Application.Current.Resources["TransparentBrush"];
    public Thickness MessagePadding => CanEdit ? new Thickness(19, 11, 19, 12) : new Thickness(0);
    public CornerRadius MessageCornerRadius => CanEdit ? new CornerRadius(18, 4, 18, 18) : new CornerRadius(0);
    public string ProseRole => IsAssistant ? "reply" : CanEdit ? "question" : "";
    public bool CompactCopy => !IsAssistant;
    public string VideoCaption => UiLanguage.Pick("转视频", "To video");
    public string ImageCaption => UiLanguage.Pick("转生图", "To image");
    public string ImageDraftLabel => UiLanguage.Pick("用这段回复新建生图草稿", "Start an image draft from this reply");
    public bool IsAssistant => TranscriptPresentationPolicy.IsAssistant(Label);
    public Visibility AssistantVisibility => IsAssistant ? Visibility.Visible : Visibility.Collapsed;
    public Visibility CopyVisibility => !_isEditing && TranscriptPresentationPolicy.CanCopy(Label)
        ? Visibility.Visible : Visibility.Collapsed;
    public string CopyLabel => IsAssistant
        ? UiLanguage.Pick("复制回复", "Copy response") : UiLanguage.Pick("复制提问", "Copy message");
    public string CopyAutomationId => IsAssistant ? "AssistantMessageCopyAction" : "UserMessageCopyAction";
    public string ReferenceAutomationId => IsAssistant ? "QuoteAssistantMessage" : "QuoteUserMessage";
    public string ReferenceLabel => UiLanguage.Pick("选段引用到新对话", "Quote in a new chat");
    public string ReviseLabel => UiLanguage.Pick("修改回答、预览关联或撤销", "Revise, review related changes or undo");
    public string EvidenceLabel => UiLanguage.Pick("查看依据", "View sources");
    public string EvidenceAutomationId => "AnswerEvidenceButton_" + TurnId;
    public Visibility ReviseVisibility => IsAssistant && !_isStreaming ? Visibility.Visible : Visibility.Collapsed;
    internal string? SelectedExcerpt { get; set; }
    internal ChatReference? SentReference { get; private set; }
    public Visibility SourceVisibility => SentReference is null ? Visibility.Collapsed : Visibility.Visible;
    public string SourceLabel => UiLanguage.Pick("查看引用原文", "View quoted passage");
    internal void SetSource(ChatReference? source)
    {
        SentReference = source;
        OnPropertyChanged(nameof(SourceVisibility));
    }
    private bool _videoAvailable, _imageAvailable;
    public Visibility VideoDraftVisibility => _videoAvailable && IsAssistant && !_isStreaming && !_isEditing
        ? Visibility.Visible : Visibility.Collapsed;
    public Visibility ImageDraftVisibility => _imageAvailable && IsAssistant && !_isStreaming && !_isEditing
        ? Visibility.Visible : Visibility.Collapsed;
    internal void SetDraftAvailability(bool video, bool image)
    {
        if ((_videoAvailable, _imageAvailable) == (video, image)) return;
        (_videoAvailable, _imageAvailable) = (video, image);
        OnPropertyChanged(nameof(VideoDraftVisibility));
        OnPropertyChanged(nameof(ImageDraftVisibility));
    }

    public Visibility ReadVisibility => IsAssistant && !_isEditing ? Visibility.Visible : Visibility.Collapsed;
    public string ReadLabel => UiLanguage.Pick("展开阅读", "Read full response");
    public string ReadAutomationLabel => UiLanguage.Pick("阅读完整回复", "Read full response");
    public bool CanEdit { get; }
    public bool IsEditing => _isEditing;
    public Visibility EditVisibility
        => CanEdit && !_isStreaming && !_isEditing ? Visibility.Visible : Visibility.Collapsed;
    public Visibility EditingVisibility
        => _isEditing ? Visibility.Visible : Visibility.Collapsed;
    public bool IsStreaming => _isStreaming;
    public ImageSource? BrandIconSource => _brandIconSource;
    /// <summary>Legacy plain-text stream surface — kept collapsed; live Markdown is used instead.</summary>
    public Visibility StreamingVisibility => Visibility.Collapsed;
    /// <summary>Markdown body is shown unless this user turn is being edited.</summary>
    public Visibility FormattedVisibility => _isEditing ? Visibility.Collapsed : Visibility.Visible;

    public event PropertyChangedEventHandler? PropertyChanged;

    public void UpdateStreamingText(string text) => Text = text;

    public void SetBrandIcon(ImageSource? source)
    {
        if (ReferenceEquals(_brandIconSource, source)) return;
        _brandIconSource = source;
        OnPropertyChanged(nameof(BrandIconSource));
    }

    /// <summary>Reuse a finished assistant bubble for continuation streaming.</summary>
    public void ResumeStreaming(string text)
    {
        Text = text;
        if (_isStreaming) return;
        _isStreaming = true;
        OnPropertyChanged(nameof(ReviseVisibility));
        OnPropertyChanged(nameof(VideoDraftVisibility));
        OnPropertyChanged(nameof(ImageDraftVisibility));
        OnPropertyChanged(nameof(IsStreaming));
        if (_apiInterrupted) OnPropertyChanged(nameof(DisplayLabel));
        OnPropertyChanged(nameof(StreamingVisibility));
        OnPropertyChanged(nameof(FormattedVisibility));
    }

    public void Complete(string text)
    {
        Text = text;
        if (!_isStreaming) return;
        _isStreaming = false;
        OnPropertyChanged(nameof(ReviseVisibility));
        OnPropertyChanged(nameof(VideoDraftVisibility));
        OnPropertyChanged(nameof(ImageDraftVisibility));
        OnPropertyChanged(nameof(IsStreaming));
        if (_apiInterrupted) OnPropertyChanged(nameof(DisplayLabel));
        // Visibility props stay constant (always Markdown); still notify for any binding that watches them.
        OnPropertyChanged(nameof(StreamingVisibility));
        OnPropertyChanged(nameof(FormattedVisibility));
        OnPropertyChanged(nameof(EditVisibility));
    }

    public System.Collections.ObjectModel.ObservableCollection<EditableChatFile> EditFileRows { get; } = [];
    internal IReadOnlyList<ChatAttachment> EditFiles => EditFileRows.Select(row => row.File).ToArray();
    internal ChatReference? EditQuote { get; private set; }
    internal bool ReviewedSavedQuote { get; private set; }
    public Visibility EditQuoteVisibility => EditQuote is null ? Visibility.Collapsed : Visibility.Visible;
    public string EditQuoteSummary => EditQuote is { } quote
        ? quote.Count > 1 ? UiLanguage.Pick($"核对 {quote.Count} 段引用", $"Review {quote.Count} passages")
            : UiLanguage.Pick("引用", "Quote") + $"《{quote.Title}》  " + ConversationSession.ShortTitle(quote.Excerpt,42) : "";
    public string RemoveQuoteLabel => UiLanguage.Pick("移除引用", "Remove quote");

    internal void SetEditQuote(ChatReference? quote, bool reviewed = true)
    {
        EditQuote = quote;
        ReviewedSavedQuote = reviewed;
        OnPropertyChanged(nameof(EditQuoteSummary));
        OnPropertyChanged(nameof(EditQuoteVisibility));
    }

    internal void BeginEdit(ChatTurnInput input, bool hadQuote = false)
    {
        if (!CanEdit || _isStreaming) return;
        EditText = input.Prompt;
        // An edit can remove a quote from the sent turn or from its later retry.
        // Preserve that choice even when the prompt still names the source.
        SetEditQuote(input.Reference, reviewed: input.Reference is null && (hadQuote || SentReference is not null));
        EditFileRows.Clear();
        foreach (var file in input.Files) EditFileRows.Add(new EditableChatFile(this, file, false));
        if (_isEditing) return;
        _isEditing = true;
        NotifyEditState();
    }

    public void CancelEdit()
    {
        EditText = Text;
        SetEditQuote(null,reviewed:false);
        EditFileRows.Clear();
        if (!_isEditing) return;
        _isEditing = false;
        NotifyEditState();
    }

    private void NotifyEditState()
    {
        OnPropertyChanged(nameof(CopyVisibility));
        OnPropertyChanged(nameof(ReadVisibility));
        OnPropertyChanged(nameof(VideoDraftVisibility));
        OnPropertyChanged(nameof(ImageDraftVisibility));
        OnPropertyChanged(nameof(IsEditing));
        OnPropertyChanged(nameof(EditVisibility));
        OnPropertyChanged(nameof(EditingVisibility));
        OnPropertyChanged(nameof(FormattedVisibility));
    }

    private void OnPropertyChanged([CallerMemberName] string? name = null)
        => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(name));
}
