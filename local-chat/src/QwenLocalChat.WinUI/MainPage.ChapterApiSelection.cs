using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private sealed record ChapterRetry(string Id, string Request, ConversationDraftRecovery? Saved = null);

    private async Task RevisitChapterAsync(ConversationSession owner, int index)
    {
        // The receipt identifies the original chapter, not permission to send its contents again.
        if (SelectedChatApi == null)
        {
            SetNotice(ArtText("这次选段只发送一次。请先选择 API 连接，再重新选段。",
                "This passage was sent once. Select an API connection before choosing the text again."), WarningText);
            return;
        }
        try
        {
            var request = owner.History[index];
            var reply = owner.History.ElementAtOrDefault(index + 1);
            if (reply?.TurnId != request.TurnId || reply?.Evidence?.Items.FirstOrDefault() is not { Kind: "book" } source
                || source.Id.Split('/') is not [var work, var chapter]
                || StudioStore.Load().Works.SingleOrDefault(w => w.Id == work)?.Chapters.Any(c => c.Id == chapter) != true)
            {
                SetNotice(ArtText("找不到原章节。未发送，请从作品中重新选段。",
                    "Original chapter unavailable. Nothing sent. Choose a passage from your work."), WarningText);
                return;
            }
            await ManageChaptersAsync(owner, work, retry: new(chapter, request.Content));
        }
        catch (Exception error)
        {
            if (ChapterOwner(owner)) SetNotice(error.Message, ErrorText);
        }
    }

    private async Task<bool> ReviewChapterApiAsync(ConversationSession owner, CreativeWork work,
        BookChapter chapter, CreativePiece excerpt, ChatApiProfile profile, ChapterRetry? retry)
    {
        if (!ChapterOwner(owner) || SelectedChatApi != profile) throw new InvalidOperationException(SelectApiAgain);
        var options = new List<(string Key, string Label)> { ("", ArtText("不带资料", "No card")) };
        foreach (var pin in chapter.Pins)
        {
            if (work.ChapterApiCard(chapter, pin) is not { } card) continue;
            var latest = work.Items.Single(i => i.Id == card.Id).Latest.Revision;
            var update = latest == pin.Revision ? "" : ArtText($"（现为 v{latest}）", $" (latest v{latest})");
            var label = $"{KindName(card.Kind)} · {card.Name}{EntrySuffix(work, card)} · v{pin.Revision}{update}";
            options.Add((pin.ItemId, label));
        }
        bool entire = excerpt.Text.AsSpan().Trim().SequenceEqual(chapter.Text.AsSpan().Trim());
        var range = ChatField("BookApiRange", entire ? ArtText("已选整章正文", "Entire chapter selected") :
            ArtText("已选正文", "Selected passage"), excerpt.Text, multiline: true);
        range.IsReadOnly = true;
        var request = ChatField("BookApiRequest", ArtText("本次要求", "Request"), retry?.Request ?? "", multiline: true);
        var choice = ChatChoice(ArtText("本章固定资料（可选一张）", "Pinned card for this chapter (optional)"),
            "BookApiCard", options, "");
        choice.IsEnabled = options.Count > 1;
        var source = WorkTitle(work) + "\n" + ChapterName(chapter);
        var panel = new StackPanel { Spacing = 8, Children = {
            ArtNote(source), range, request, choice
        } };
        if (chapter.Pins.Length == 0)
            panel.Children.Add(ArtNote(ArtText("本章还没有固定资料。可在「定稿与前情」选择版本。",
                "No cards are pinned. Choose a version in Version & context.")));
        else if (options.Count - 1 < chapter.Pins.Length)
            panel.Children.Add(ArtNote(ArtText("已隐藏失效的固定版本。可返回「定稿与前情」核对。",
                "Unavailable pins are hidden. Review them in Version & context.")));
        panel.Children.Add(ArtNote(ArtText("下一步核对发给以下连接的文字。不会带入旧问答、当前稿、附件或聊天引用。",
            "Review the text for this connection next. History, the chat draft, files and chat references stay out.") +
            "\n" + CurrentApiLabel(profile)));
        var dialog = ChatDialog(ArtText("选段与资料", "Passage and card"), panel,
            ArtText("预览发送内容", "Preview text"));
        dialog.IsPrimaryButtonEnabled = !string.IsNullOrWhiteSpace(request.Text);
        request.TextChanged += (_, _) => dialog.IsPrimaryButtonEnabled = !string.IsNullOrWhiteSpace(request.Text);
        while (await dialog.ShowAsync() == ContentDialogResult.Primary)
        {
            if (!ChapterOwner(owner) || SelectedChatApi != profile) throw new InvalidOperationException(SelectApiAgain);
            if (QuoteText(range.Text) != QuoteText(excerpt.Text)) throw MissingSource();
            var key = ChoiceKey(choice);
            var pin = key == "" ? null : chapter.Pins.Single(p => p.ItemId == key);
            var review = ChapterApiSelection.Create(work, excerpt, pin, request.Text, owner, profile, UiLanguage.IsEnglish);
            var result = await ConfirmChapterApiAsync(review, profile, source + "\n" + options.Single(o => o.Key == key).Label, entire);
            if (!ChapterOwner(owner) || SelectedChatApi != profile) throw new InvalidOperationException(SelectApiAgain);
            if (result == ContentDialogResult.Secondary) continue;
            if (result != ContentDialogResult.Primary) return false;
            var accepted = await SendAsync(forcedUserMessage: review.Request, skipAttachments: true, chapterApi: review);
            // A failed retry has its own copy of the latest request. Never remove an
            // unrelated recovery or the user's regular chat draft.
            if (accepted && retry?.Saved is { } saved) RemoveSavedChapterRequest(owner, saved);
            return accepted;
        }
        return false;
    }

    private async Task<ContentDialogResult> ConfirmChapterApiAsync(ChapterApiSelection review,
        ChatApiProfile profile, string source, bool entire)
    {
        var preview = ChatField("BookApiPreview", ArtText("本次发送的全部文字", "Complete text to send"),
            review.Text, multiline: true);
        preview.IsReadOnly = true;
        preview.MaxHeight = 260;
        var panel = new StackPanel { Spacing = 8, Children = {
            ArtNote(CurrentApiLabel(profile) + $"  ·  {profile.Protocol}  ·  #{Short(profile.ServiceId)}", "BookApiTarget"),
            ArtNote(entire ? source + "\n" + ArtText("已选整章正文", "Entire chapter selected") : source, "BookApiSource"),
            preview,
            ArtNote(DescribeApiBudget(ApiContextBudget.For(profile, [review.Text]))),
            ArtNote(ArtText("只发送框内文字。回复保存在当前对话，下一问不会自动带上这一轮。章节和未发草稿保持原样。",
                "Only the text in the box will be sent. The reply stays in this chat. The next question skips this exchange. Your chapter and unsent draft stay intact."))
        } };
        var dialog = ChatDialog(ArtText("核对选段和连接", "Review passage and connection"), panel,
            entire ? ArtText("确认发送整章", "Send entire chapter") : ArtText("确认发送一次", "Send once"),
            ArtText("返回修改", "Back to edit"));
        var result = await dialog.ShowAsync();
        if (result == ContentDialogResult.Primary && QuoteText(preview.Text) != QuoteText(review.Text))
            throw MissingSource();
        return result;
    }

    private Task<bool> SubmitChapterApiAsync(ConversationSession owner, ChapterApiSelection review)
    {
        if (!ChapterOwner(owner) || SelectedChatApi is not { } profile) throw new InvalidOperationException(SelectApiAgain);
        var settings = _shared.Settings;
        var turn = review.Confirm(StudioStore.Load(), owner, profile, settings.StreamResponses,
            TimeSpan.FromSeconds(settings.RequestTimeoutSeconds));
        return SubmitChatTurnAsync(turn, owner);
    }

    private async Task RecoverChapterRequestAsync(ConversationSession owner, ConversationDraftRecovery saved)
    {
        if (!owner.PendingRecoveries.Contains(saved) || saved.ChapterSource is null) return;
        try
        {
            var ids = saved.ChapterSource.Split('/');
            var book = ids.Length == 2 ? StudioStore.Load().Works.SingleOrDefault(w => w.Id == ids[0]) : null;
            var chapter = book?.Chapters.SingleOrDefault(c => c.Id == ids[1]);
            var note = chapter == null || book == null
                ? ArtText("找不到原章节。可以复制下面的要求。", "Original chapter unavailable. You can copy the request below.")
                : WorkTitle(book) + "\n" + ChapterName(chapter) + "\n" +
                  (SelectedChatApi == null ? ArtText("请先选择 API 连接。", "Select an API connection first.")
                  : ArtText("只取回要求。选段和资料需要重新选择，确认后才会发送。", "Only the request was saved. Select and review the passage and any card again."));
            var body = new StackPanel { Spacing = 12, Children = { ChatNote(note), ChatNote(saved.Input) } };
            var dialog = ChatDialog(ArtText("取回选段要求", "Recover passage request"), body,
                ArtText("重新选段", "Select passage"), ArtText("移除这条备份", "Remove saved request"));
            dialog.IsPrimaryButtonEnabled = chapter != null && SelectedChatApi != null;
            var result = await dialog.ShowAsync();
            if (!ChapterOwner(owner) || !owner.PendingRecoveries.Contains(saved)) return;
            if (result == ContentDialogResult.Secondary)
            {
                RemoveSavedChapterRequest(owner, saved);
                return;
            }
            if (result == ContentDialogResult.Primary && chapter != null && book != null && SelectedChatApi != null)
                await ManageChaptersAsync(owner, book.Id, retry: new(chapter.Id, saved.Input, saved));
        }
        catch (Exception error)
        {
            if (ChapterOwner(owner)) SetNotice(error.Message, ErrorText);
        }
    }

    private void RemoveSavedChapterRequest(ConversationSession owner, ConversationDraftRecovery saved)
    {
        if (!owner.PendingRecoveries.Remove(saved)) return;
        PersistSessions();
        if (ChapterOwner(owner)) RefreshDraftRecoverySurface();
    }
}
