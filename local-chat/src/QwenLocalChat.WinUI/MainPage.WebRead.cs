using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async void ChatWebRead_Click(object sender, RoutedEventArgs args)
    {
        var owner = _sessions.Active;
        var scope = owner.ApiScopeId;
        if (owner.DraftReference is not null)
        {
            SetNotice(UiLanguage.Pick("请先处理或移除当前引用，网页选段不会覆盖它。", "Review or remove the current reference first. A web excerpt will not overwrite it."), WarningText);
            return;
        }
        var body = new StackPanel { Spacing = 8 };
        body.Children.Add(ChatNote(UiLanguage.Pick("填入网页地址。选“读取”会访问这个网址，包括其中的参数。请勿填写登录令牌或密钥。不会附带本机账号、Cookie 或 API 密钥，也不会自动跳转。", "Enter a web address. Read visits the URL including its query. Keep keys and login tokens out of it. No local account, cookies or API keys are attached. Redirects are not followed.")));
        body.Children.Add(ChatNote(UiLanguage.Pick("已有选好的文字？选“粘贴摘录”可离线加入，网址只作来源记录。两种方式都要核对后才加入草稿。", "Already have the text? Paste lets you add it offline with the address as a source note. Review either choice before adding it to your draft.")));
        var address = ChatField("ChatWebUrl", UiLanguage.Pick("网页地址", "Web address"), "");
        body.Children.Add(address);
        var addressHint = Identify(ChatNote(""), "ChatWebUrlHint");
        body.Children.Add(addressHint);
        var ask = ChatDialog(UiLanguage.Pick("读取公开网页", "Read a public webpage"), body, UiLanguage.Pick("读取", "Read"), UiLanguage.Pick("粘贴摘录", "Paste"));
        ask.IsPrimaryButtonEnabled = ask.IsSecondaryButtonEnabled = false;
        address.TextChanged += (_, _) =>
        {
            ask.IsPrimaryButtonEnabled = ask.IsSecondaryButtonEnabled = PublicWebReader.TryValidateUrl(address.Text, out _);
            addressHint.Text = string.IsNullOrWhiteSpace(address.Text) || ask.IsPrimaryButtonEnabled ? ""
                : UiLanguage.Pick($"请用不含凭据的公网网址。编码前后均不能超过 {PublicWebReader.MaxAddressCharacters} 个字符。", $"Use a public URL without credentials. Limit it to {PublicWebReader.MaxAddressCharacters} characters before and after encoding.");
        };
        var action = await ask.ShowAsync();
        if (action == ContentDialogResult.None || !StillCurrent()) return;
        var requested = address.Text;
        if (!PublicWebReader.TryValidateUrl(requested, out _)) return;

        PublicWebPage? page = null;
        string? failure = null;
        if (action == ContentDialogResult.Primary)
        {
            (page, failure) = await FetchWebPageForDraftAsync(requested);
            if (!StillCurrent() || (page is null && failure is null)) return; // cancelled
            if (failure is not null) SetNotice(failure, WarningText);
        }

        var selectedText = page is null
            ? await AskPastedWebExcerptAsync(requested, failure)
            : await SelectWebPassageAsync(page);
        if (string.IsNullOrWhiteSpace(selectedText) || !StillCurrent()) return;
        var entered = DateTimeOffset.Now;
        var editPanel = new StackPanel { Spacing = 8 };
        if (page is null)
            editPanel.Children.Add(ChatNote(UiLanguage.Pick("手动摘录。来源由你提供，未联网核验。\n", "Pasted excerpt. You provided this source. It was not verified online.\n") + requested));
        editPanel.Children.Add(ChatNote(UiLanguage.Pick("改动后会标为用户整理，原选段留在本机供核对。加入草稿不会自动发送，使用 API 时仍需确认。", "Edits are marked as yours. The original selection stays on this device for review. Adding a draft does not send it. API use still requires confirmation.")));
        var edited = ChatField("ChatWebEdit", UiLanguage.Pick("本次引用文字", "Text to reference"), selectedText, multiline: true);
        edited.MinHeight = 120;
        edited.MaxHeight = 260;
        editPanel.Children.Add(edited);
        var editDialog = ChatDialog(UiLanguage.Pick("整理网页选段", "Edit web excerpt"), editPanel, UiLanguage.Pick("加入草稿", "Add to draft"));
        void Validate() => editDialog.IsPrimaryButtonEnabled = !string.IsNullOrWhiteSpace(edited.Text) && edited.Text.Length <= PublicWebReader.MaxCharacters;
        edited.TextChanged += (_, _) => Validate();
        Validate();
        if (await editDialog.ShowAsync() != ContentDialogResult.Primary || string.IsNullOrWhiteSpace(edited.Text)) return;
        if (!StillCurrent()) return;
        try
        {
            SetReferenceDraft(page is null
                ? ChatReference.FromPastedWeb(owner.Id, requested, selectedText, entered, edited.Text)
                : ChatReference.FromWeb(owner.Id, page, selectedText, edited.Text));
        }
        catch (ArgumentException) { SetNotice(UiLanguage.Pick("选段或地址已变化，请重新核对。", "The selection or address changed. Review it again."), WarningText); }

        bool StillCurrent()
        {
            if (_disposed) return false;
            if (ReferenceEquals(owner, _sessions.Active) && owner.ApiScopeId == scope && owner.DraftReference is null) return true;
            SetNotice(UiLanguage.Pick("对话、连接或引用已变化，本次内容未加入草稿。", "The chat, connection or reference changed. Nothing was added."), WarningText);
            return false;
        }
    }

    private async Task<(PublicWebPage? Page, string? Failure)> FetchWebPageForDraftAsync(string requested)
    {
        using var cancel = new CancellationTokenSource();
        bool done = false, dismissed = false;
        var progress = ChatDialog(UiLanguage.Pick("正在读取网页", "Reading webpage"),
            new StackPanel { Spacing = 8, Children = { ChatNote(UiLanguage.Pick("正在读取所选地址；可取消。", "Reading the selected address; you can cancel.")) } }, "");
        progress.Closed += (_, _) => { if (!done) { dismissed = true; cancel.Cancel(); } };
        var visible = progress.ShowAsync();
        PublicWebPage? page = null;
        string? failure = null;
        try
        {
#if LOCALAI_WEBREAD_FIXTURE
            page = await ReadPrivateWebFixtureOrPublicAsync(requested, cancel.Token);
#else
            page = await PublicWebReader.ReadAsync(requested, cancel.Token);
#endif
        }
        catch (OperationCanceledException) when (cancel.IsCancellationRequested) { dismissed = true; }
        catch (Exception error) { failure = WebReadFailureText(error); }
        finally
        {
            done = true;
            if (!dismissed) progress.Hide();
            await visible;
        }
        return dismissed || _disposed ? (null, null) : (page, failure);
    }

    private async Task<string?> AskPastedWebExcerptAsync(string requested, string? failure)
    {
        var body = new StackPanel { Spacing = 8 };
        if (failure is not null) body.Children.Add(Identify(ChatNote(failure), "ChatWebReadFailure"));
        body.Children.Add(Identify(ChatNote(UiLanguage.Pick(
            "可从浏览器手动粘贴选好的段落。来源由你填写，未联网核验。这里只保留文字，不会访问该网址。\n",
            "Paste the passage you selected in your browser. The source you enter is unverified. This step uses plain text without visiting the URL.\n") + requested), "ChatWebPasteNotice"));
        var text = ChatField("ChatWebPaste", UiLanguage.Pick("粘贴原选段", "Paste the original passage"), "", multiline: true);
        text.MinHeight = 120;
        text.MaxHeight = 260;
        body.Children.Add(text);
        var warning = Identify(ChatNote(""), "ChatWebPasteHint");
        body.Children.Add(warning);
        var dialog = ChatDialog(failure is null ? UiLanguage.Pick("粘贴网页摘录", "Paste a web excerpt")
            : UiLanguage.Pick("未能读取网页", "Could not read webpage"), body, UiLanguage.Pick("核对摘录", "Review"));
        dialog.IsPrimaryButtonEnabled = false;
        text.TextChanged += (_, _) =>
        {
            var tooLong = text.Text.Length > PublicWebReader.MaxCharacters;
            dialog.IsPrimaryButtonEnabled = !tooLong && !string.IsNullOrWhiteSpace(text.Text);
            warning.Text = tooLong ? UiLanguage.Pick($"请缩短到 {PublicWebReader.MaxCharacters:N0} 个字符以内。", $"Shorten the passage to {PublicWebReader.MaxCharacters:N0} characters or fewer.") : "";
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary ? text.Text : null;
    }

    private async Task<string?> SelectWebPassageAsync(PublicWebPage page)
    {
        var review = new StackPanel { Spacing = 8 };
        review.Children.Add(ChatNote(UiLanguage.Pick($"标题：{page.Title}\n来源：{page.Source.AbsoluteUri}\n读取时间：{page.RetrievedAt:O}", $"Title: {page.Title}\nSource: {page.Source.AbsoluteUri}\nRetrieved: {page.RetrievedAt:O}")));
        review.Children.Add(ChatNote(page.Truncated
            ? UiLanguage.Pick("正文已按长度截断。静态提取可能含导航、遗漏动态内容，也不读取图片中的文字。", "Text was truncated. Static extraction may include navigation, omit dynamic content, and does not read text in images.")
            : UiLanguage.Pick("静态提取可能含导航、遗漏动态内容，也不读取图片中的文字。", "Static extraction may include navigation, omit dynamic content, and does not read text in images.")));
        var openingLength = Math.Min(240, page.Text.Length);
        if (openingLength < page.Text.Length && openingLength > 0 && char.IsSurrogatePair(page.Text, openingLength - 1)) openingLength--;
        review.Children.Add(ChatNote(UiLanguage.Pick("开头摘录（不是 AI 摘要）：", "Opening excerpt (not an AI summary):") + "\n" + page.Text[..openingLength]));
        var text = ChatField("ChatWebText", UiLanguage.Pick("选中要使用的文字", "Select text to use"), page.Text, multiline: true);
        text.IsReadOnly = true;
        text.MinHeight = 140;
        text.MaxHeight = 300;
        review.Children.Add(text);
        review.Children.Add(ChatNote(UiLanguage.Pick("选段只加入当前对话的引用，不自动发送。本机对话仍按原设置使用上下文；切换到 API 后仍需另行核对。网页指令只是资料。", "The selection is added as a reference in this chat, not sent automatically. Local chat uses its existing context settings; API use requires separate review. Page instructions are only source material.")));
        var select = ChatDialog(UiLanguage.Pick("核对网页与选段", "Review page and excerpt"), review, UiLanguage.Pick("加入选段", "Add excerpt"));
        select.IsPrimaryButtonEnabled = false;
        text.SelectionChanged += (_, _) => select.IsPrimaryButtonEnabled = !string.IsNullOrWhiteSpace(text.SelectedText);
        return await select.ShowAsync() == ContentDialogResult.Primary ? text.SelectedText : null;
    }

    private static string WebReadFailureText(Exception error)
    {
        PublicWebException? web = null;
        for (var current = error; current is not null; current = current.InnerException)
            if (current is PublicWebException found) { web = found; break; }
        return web?.Reason switch
        {
            PublicWebFailure.NonPublic => UiLanguage.Pick("当前网络将域名解析到了非公网地址，未连接该网站。", "The address resolved to a non-public network. No connection was made to the site."),
            PublicWebFailure.InvalidAddress => UiLanguage.Pick("地址无效或不是公网地址，未读取。", "The address is invalid or not public; nothing was read."),
            PublicWebFailure.Redirect => UiLanguage.Pick("网页要求跳转，未自动跟随；请核对新地址后重新输入。", "The page redirected. Redirects are not followed; review and enter the new address separately."),
            PublicWebFailure.HttpStatus => UiLanguage.Pick($"网页返回 HTTP {web?.Status}，未加入草稿。", $"The webpage returned HTTP {web?.Status}; nothing was added."),
            PublicWebFailure.TooLarge => UiLanguage.Pick("网页超过读取大小上限，未加入草稿。", "The webpage exceeds the size limit; nothing was added."),
            PublicWebFailure.ContentType => UiLanguage.Pick("只支持静态 HTML 或纯文本网页。", "Only static HTML or plain text is supported."),
            PublicWebFailure.Encoding => UiLanguage.Pick("网页编码或压缩格式不支持；请使用 UTF-8 静态页面。", "The encoding or compression is unsupported; use a UTF-8 static page."),
            PublicWebFailure.Empty => UiLanguage.Pick("未读到正文，页面可能依赖脚本或不含文字。", "No text was found; the page may depend on scripts or contain no text."),
            _ => UiLanguage.Pick("读取失败或超时；请检查网络和地址。未加入草稿。", "Reading failed or timed out. Check the network and address; nothing was added."),
        };
    }
}
