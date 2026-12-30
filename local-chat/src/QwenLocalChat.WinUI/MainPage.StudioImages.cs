using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    partial void ReviewStudioImage(ImageSession task, ref Task<bool>? review)
    {
        if (task.FromWorkspace || task.ChatSource != null || task.ParentId != null)
            review = CheckLegacyImageAsync(task);
    }

    private async Task<bool> CheckLegacyImageAsync(ImageSession task)
    {
        try
        {
            if (_images!.StudioRepairs?.ContainsKey(task.Id) == true) return true;
            var trip = StudioStore.Load().Trips.FirstOrDefault(t =>
                t.Destination == StudioArea.Image && t.TargetSession == task.Frame && _images!.TargetSeries(task.Frame) == task.Series);
            if (trip == null || trip.StructuredImage || trip.Picks.Length == 0) return true;
            CaptureImageDraft(task);
            if (StudioImageDraft.Review(trip,task) is not { } preview) return true;
            if (_studioBusy || _disposed) return false;
            _studioBusy = true;
            try { return await ReviewLegacyAsync(task,preview,true); }
            finally { _studioBusy = false; }
        }
        catch (Exception e)
        {
            if (!_disposed) SetImageStatus(ArtText("未能核对原稿，未提交。","Could not verify the original. Nothing submitted. ") + e.Message);
            return false;
        }
    }

    private void AddLegacyImageActions(StudioSheet sheet,CreativeTrip trip,ImageSession task)
    {
        if (task.State == ImageState.Running) return;
        if (_images!.StudioRepairs?.GetValueOrDefault(task.Id) is { } change)
            sheet.Add("StudioUndoSplit",ArtText("对照拆分前的原稿…","Review original draft…"),() => RestoreLegacyAsync(task,change));
        else if (StudioImageDraft.Review(trip,task) is { } preview)
            sheet.Add("StudioSplit",ArtText("核对旧稿中的重复资料…","Review repeated material notes…"),
                () => ReviewLegacyAsync(task,preview,false));
    }

    private static TextBlock SelectableNote(string value,string id)
    {
        var note = ArtNote(value,id);
        note.IsTextSelectionEnabled = true;
        return note;
    }

    private async Task<bool> ReviewLegacyAsync(ImageSession task,StudioImageReview change,bool submitting)
    {
        var body = new StackPanel { Spacing=8 };
        body.Children.Add(ArtNote(change.Exact
            ? ArtText("旧版把资料也写进正文。拆分后，换装和取消只看当前勾选。原稿保留，可从「作品」撤回。",
                "Earlier versions copied materials into the prompt. Separate them to follow the current selection. Restore the original in Works.")
            : ArtText("旧稿有改动或搭配冲突，已保留全文和现有勾选。请对照当时的资料，手动移除确认多余的部分。",
                "The prompt changed or outfits conflict. All text and selections are kept. Remove only the notes you no longer want.")));
        body.Children.Add(ArtNote(ArtText("当时带来的资料","Original material notes")));
        body.Children.Add(SelectableNote(change.Block,"StudioLegacyBlock"));
        if (change.Exact)
        {
            body.Children.Add(ArtNote(ArtText("拆分前","Before")));
            body.Children.Add(SelectableNote(change.Before,"StudioLegacyBefore"));
        }
        var editor = TranslationField("StudioLegacyEditor",ArtText("保留在画稿里的文字","Text to keep"),change.Proposed);
        body.Children.Add(editor);
        body.Children.Add(ArtNote(ArtText("拆分后将提交的描述","Prompt after separation")));
        var actual = SelectableNote("","StudioLegacyActual");
        body.Children.Add(actual);
        var confirm = ArtDialog("StudioSplit",ArtText("核对旧画稿","Review old draft"),body,ArtText("保存拆分","Save split"));
        if (submitting) confirm.SecondaryButtonText = ArtText("按原稿提交","Submit unchanged");
        void Show()
        {
            try { actual.Text = change.AfterPlan.Prepare(editor.Text).Prompt; }
            catch (InvalidDataException error) { actual.Text = error.Message; }
            confirm.IsPrimaryButtonEnabled = change.Exact || editor.Text.ReplaceLineEndings() != change.Before.ReplaceLineEndings();
        }
        editor.TextChanged += (_,_) => Show();
        Show();
        var decision = await confirm.ShowAsync();
        if (decision == ContentDialogResult.None) return false;
        if (_disposed || !ShowingImages || _images!.Active != task || task.State == ImageState.Running ||
            ImagePrompt.Text.ReplaceLineEndings() != change.Before.ReplaceLineEndings() ||
            task.Draft != change.Before || task.DraftPlan != change.BeforePlan) throw MissingSource();
        if (decision == ContentDialogResult.Secondary) return submitting;
        var accepted = editor.Text.ReplaceLineEndings() == change.Proposed.ReplaceLineEndings() ? change.Proposed : editor.Text;
        _images.ApplyStudioReview(change,accepted);
        if (!SaveImages())
        {
            _images.RevertStudioReview(task.Id);
            throw new IOException();
        }
        BindImageTask();
        SetImageStatus(ArtText("已拆分，核对后再生成。可从「作品」找回原稿。","Separated. Review before generating. The original is in Works."));
        return false;
    }

    private async Task RestoreLegacyAsync(ImageSession task,StudioImageReview change)
    {
        var body = new StackPanel { Spacing=8 };
        body.Children.Add(ArtNote(ArtText("拆分前","Original")));
        body.Children.Add(SelectableNote(change.Before,"StudioLegacyOriginal"));
        body.Children.Add(ArtNote(ArtText("现在","Current")));
        body.Children.Add(SelectableNote(task.Draft,"StudioLegacyCurrent"));
        var canRestore = _images!.CanRevertStudioReview(task);
        if (!canRestore) body.Children.Add(ArtNote(ArtText("拆分后又改过，保留现在的稿子。可选中原文复制。",
            "There are later edits. Copy from the original without replacing your current draft.")));
        var dialog = ArtDialog("StudioUndoSplit",ArtText("对照原稿","Compare original"),body,
            canRestore ? ArtText("撤回拆分","Undo split") : "");
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || !canRestore) return;
        if (_disposed || !ShowingImages || _images.Active != task || !_images.CanRevertStudioReview(task)) throw MissingSource();
        var before = task.DraftPlan;
        _images.RevertStudioReview(task.Id);
        if (!SaveImages())
        {
            _images.ApplyStudioReview(change with { BeforePlan=task.DraftPlan,AfterPlan=before },change.Proposed);
            throw new IOException();
        }
        BindImageTask();
    }
}
