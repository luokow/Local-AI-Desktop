using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed class EditableChatFile
{
    internal TranscriptEntry Owner { get; }
    internal ChatAttachment File { get; }
    public string Summary { get; }
    public string ReplaceLabel => UiLanguage.Pick("重选", "Replace");
    public string RemoveLabel => UiLanguage.Pick("移除", "Remove");

    internal EditableChatFile(TranscriptEntry owner, ChatAttachment file, bool replaced)
    {
        Owner = owner;
        File = file;
        var note = file.Kind == ChatAttachmentKind.Image
            ? file.HasImageForModel ? UiLanguage.Pick("图片仅本次使用", "Image for this turn only") : UiLanguage.Pick("需重选图片", "Reselect image")
            : !file.HasTextForModel ? UiLanguage.Pick("缺少原文", "Missing content")
            : replaced ? UiLanguage.Pick("新选", "New") : UiLanguage.Pick("原版", "Original");
        if (file.Truncated) note += UiLanguage.Pick("节选", " excerpt");
        var size = file.HasTextForModel
            ? UiLanguage.Pick($"，{file.TextContent!.Length:N0} 字", $", {file.TextContent!.Length:N0} characters") : "";
        Summary = UiLanguage.Pick($"{file.FileName}（{note}{size}）", $"{file.FileName} ({note}{size})");
    }
}

public sealed partial class MainPage
{
    private static Image? ChatAttachmentThumbnail(string path)
    {
        try
        {
            return new Image
            {
                Source = new BitmapImage(new Uri(path)), Width = 34, Height = 34,
                Stretch = Microsoft.UI.Xaml.Media.Stretch.UniformToFill,
            };
        }
        catch { return null; }
    }

    private async void PreviewChatAttachment(string path, ChatAttachment? attachment, string name)
    {
        var body = new StackPanel { Spacing = 9 };
        body.Children.Add(ChatNote(UiLanguage.Pick("本次准备发送的附件", "Attachment prepared for this message")));
        body.Children.Add(Identify(ChatNote(path), "ChatAttachmentPath"));
        if (attachment?.HasTextForModel == true)
        {
            var state = attachment.Truncated
                ? UiLanguage.Pick("内容会按单文件上限截断，以下是实际读入的内容。", "This file is trimmed to the per-file limit. The text below is what will be read.")
                : UiLanguage.Pick("以下是本次会读入模型的内容。", "This is the text that will be read for this message.");
            body.Children.Add(ChatNote(state));
            // A single-line TextBox drops everything after the first line when Text is assigned.
            body.Children.Add(Identify(new TextBox { AcceptsReturn = true, IsReadOnly = true, Text = attachment.TextContent,
                TextWrapping = TextWrapping.Wrap, MinHeight = 100, MaxHeight = 250 }, "ChatAttachmentPreviewText"));
        }
        else if (attachment?.HasImageForModel == true)
        {
            try
            {
                var image = new Image { Source = new BitmapImage(new Uri(path)), MaxHeight = 260,
                    Stretch = Microsoft.UI.Xaml.Media.Stretch.Uniform };
                body.Children.Add(Identify(image, "ChatAttachmentPreviewImage"));
            }
            catch { /* the following message still describes the safe send scope */ }
            body.Children.Add(ChatNote(UiLanguage.Pick("图片会随本次消息发送给本机模型。历史不会保存图片内容。", "The image will be sent to the local model for this message. Its contents are not saved in history.")));
        }
        else body.Children.Add(ChatNote(UiLanguage.Pick("这个附件当前无法读入。请重选或移除。", "This attachment cannot currently be read. Replace it or remove it.")));
        var preview = ChatDialog(UiLanguage.Pick("附件预览：", "Attachment preview: ") + name, body, "");
        preview.CloseButtonText = UiLanguage.Pick("关闭", "Close");
        var owner = _sessions.Active;
        if (LocalDocumentReader.Supports(path) && !LocalDocumentReader.IsSelection(path))
            preview.SecondaryButtonText = UiLanguage.Pick("选段或校正", "Select or correct");
        if (await DialogAppearance.AllowPreviewDismiss(preview).ShowAsync() == ContentDialogResult.Secondary
            && !_disposed && ReferenceEquals(_sessions.Active,owner) && _attachmentPaths.Contains(path))
            await OpenLibraryAsync(owner,path);
    }

    private int OccurrenceFromEnd(TranscriptEntry entry)
        => entry.TurnId is not null ? 0 : TranscriptItems.Skip(TranscriptItems.IndexOf(entry) + 1)
            .Count(other => other.Label == "你" && other.Text == entry.Text);

    private static string AttachmentLabel(string path, IEnumerable<string> paths)
    {
        var name = Path.GetFileName(path);
        var peers = paths.Where(p => string.Equals(Path.GetFileName(p), name, StringComparison.OrdinalIgnoreCase))
            .ToList();
        if (peers.Count <= 1) return name;
        var suffix = name;
        for (var dir = Path.GetDirectoryName(path); !string.IsNullOrEmpty(dir); dir = Path.GetDirectoryName(dir))
        {
            var leaf = Path.GetFileName(dir);
            if (leaf.Length == 0) break;
            suffix = Path.Combine(leaf, suffix);
            if (peers.Count(p => p.EndsWith(Path.DirectorySeparatorChar + suffix, StringComparison.OrdinalIgnoreCase)) == 1)
                return suffix;
        }
        return path;
    }

    private static Button MaterialAction(string label, string id)
    {
        var button = new Button { Content = label, Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
        AutomationProperties.SetAutomationId(button, id);
        AutomationProperties.SetName(button, label);
        return button;
    }

    private async Task<ChatAttachment?> PickReplacementAsync()
    {
        try
        {
            var extensions = CurrentAttachmentPolicy().AllowedExtensions();
            if (extensions.Count == 0)
                throw new InvalidOperationException(UiLanguage.Pick("请在设置中允许文本附件。", "Enable text attachments in Settings."));
            var picker = new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId);
            foreach (var extension in extensions) picker.FileTypeFilter.Add(extension);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return null;
            var result = ChatAttachmentComposer.Load([file.Path], CurrentAttachmentPolicy());
            if (result.Readable.Count != 1)
                throw new InvalidOperationException(result.Errors.FirstOrDefault() ?? UiLanguage.Pick("文件中没有可读文字。", "No readable text in this file."));
            return result.Readable[0];
        }
        catch (Exception e)
        {
            SetNotice(e.Message, WarningText);
            return null;
        }
    }

    private void PreviewEditFile_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: EditableChatFile row } source) return;
        ShowExpandedEditor(ExpandedEditorMode.ReadOnly, row.Summary,
            row.File.Kind == ChatAttachmentKind.Image
                ? UiLanguage.Pick("图片仅在发送时交给本机模型，历史记录不保存图片内容。", "Images are sent to the local model for one turn and are not stored in history.")
                : row.File.TextContent ?? UiLanguage.Pick("当前记录没有保留正文，请重选或移除附件。", "No content is saved. Replace or remove this file."),
            UiLanguage.Pick("关闭", "Close"), returnFocus: source);
    }

    private async void ReplaceEditFile_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: EditableChatFile row }) return;
        var file = await PickReplacementAsync();
        var index = row.Owner.EditFileRows.IndexOf(row);
        if (file is null || index < 0 || !row.Owner.IsEditing || !TranscriptItems.Contains(row.Owner)) return;
        row.Owner.EditFileRows[index] = new EditableChatFile(row.Owner, file, true);
    }

    private void RemoveEditFile_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: EditableChatFile row }) row.Owner.EditFileRows.Remove(row);
    }
}
