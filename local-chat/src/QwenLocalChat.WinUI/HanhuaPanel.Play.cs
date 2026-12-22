using System.Diagnostics;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    private readonly Dictionary<string, HanhuaGameCopy> _playingCopies = new(StringComparer.OrdinalIgnoreCase);

    private HanhuaGameCopy? _lastCheckedCopy;
    private WorkspacePageText? _landingCopy;
    private bool _customLanding;

    internal void SetGameIntroduction(WorkspacePageText text, bool custom)
    {
        _landingCopy = text;
        _customLanding = custom;
        RefreshGameIntroduction();
    }

    private void RefreshGameIntroduction()
    {
        if (_landingCopy is null || _log.Count != 0 || HanhuaIntroduction is null) return;
        var copy = _customLanding ? null : _lastCheckedCopy;
        var running = copy is not null && _playingCopies.ContainsKey(copy.Folder);
        // Keep a user supplied landing headline intact; the stock landing state
        // names the work users will perform in the left-hand review canvas.
        HanhuaIntroduction.Section = _customLanding ? _landingCopy.Section : string.Empty;
        var image = SelectedKind == HanhuaKind.Image;
        if (copy is null && !_customLanding && SourceReady)
        {
            HanhuaIntroduction.Section = WideHanhuaLayout.IsActive ? "" : UiLanguage.Pick("原文 / 译文", "Original / translation");
            HanhuaIntroduction.Heading = UiLanguage.Pick("等待开始汉化", "Ready to translate");
            HanhuaIntroduction.Description = UiLanguage.Pick(
                "来源已选。开始后会在这里显示原文和译文以供校对。",
                "A source is selected. Original and translated text will appear here after translation starts.");
            return;
        }
        HanhuaIntroduction.Heading = copy is null ? (_customLanding ? _landingCopy.Heading
            : image ? UiLanguage.Pick("选择图片或目录", "Choose images or folder") : UiLanguage.Pick("选择游戏目录", "Choose a game folder"))
            : running ? UiLanguage.Pick("游戏运行中", "Game running")
            : UiLanguage.Pick("汉化版已就绪", "Ready to play");
        HanhuaIntroduction.Description = copy is null ? (_customLanding ? _landingCopy.Description : SourcePath.Length > 0 ? SourcePath : UiLanguage.Pick("选择后可查看原文，翻译完成后可逐句校对。", "Choose a source, then compare the completed translation."))
            : running ? UiLanguage.Pick("退出游戏后可以再次启动或复核译文。", "Close the game before relaunching or reviewing it.")
            : UiLanguage.Pick("可直接启动上次的汉化版，无需重新汉化。", "Launch the existing copy without translating it again.");
    }

    private bool CopyInUse(string source) => _playingCopies.Values.Any(copy => copy.Covers(source))
        || _settings is not null && HanhuaGameCopy.IsRpgRunning(source, _settings().HanhuaPackRoot);

    private HanhuaGameCopy? PlayableCopy(HanhuaJob? job) =>
        _settings is null ? null : HanhuaGameCopy.Resolve(job, _settings().HanhuaPackRoot);

    private bool ObserveCopy(HanhuaGameCopy? copy, bool refresh = false)
    {
        var changed = _lastCheckedCopy != copy;
        _lastCheckedCopy = copy;
        if (copy is null) return false;
        if (_playingCopies.ContainsKey(copy.Folder)) return true;
        if ((!changed && !refresh) || copy.FindRunning() is not { } existing) return false;
        _playingCopies.Add(copy.Folder, copy);
        _ = WatchExistingCopyAsync(copy, existing);
        return true;
    }

    private async Task WatchExistingCopyAsync(HanhuaGameCopy copy, Process existing)
    {
        using (existing)
        {
            try { await existing.WaitForExitAsync(); }
            catch (Exception ex) when (ex is InvalidOperationException or System.ComponentModel.Win32Exception) { }
            finally
            {
                _playingCopies.Remove(copy.Folder);
                if (!_shuttingDown) UpdateButtons();
            }
        }
    }

    private async Task PlayCopyAsync(HanhuaJob job, HanhuaGameCopy copy)
    {
        var session = _sessions.Active.Id;
        if (_openReviews.Contains(copy.Folder) || !_playingCopies.TryAdd(copy.Folder, copy)) return;
        UpdateButtons();
        try
        {
            var start = await Task.Run(copy.VerifiedStart);
            // A large game executable can take a moment to compare. Do not launch
            // a different session or a replacement job after the user moves on.
            if (session != _sessions.Active.Id || DisplayedJob() is not { } current || current.Id != job.Id
                || !MatchesGameSelection(current) || PlayableCopy(current) != copy) return;
            using var game = copy.FindRunning() ?? Process.Start(start)
                ?? throw new InvalidOperationException(UiLanguage.Pick("未能启动游戏。", "Could not start the game."));
            await game.WaitForExitAsync();
            if (game.ExitCode != 0 && session == _sessions.Active.Id && !ViewingRunning)
                SetIdleStatus(UiLanguage.Pick($"游戏已退出（代码 {game.ExitCode}），可从「更多」打开结果目录。",
                    $"Game exited with code {game.ExitCode}. Open the result folder from More."));
        }
        catch (Exception error)
        {
            if (session != _sessions.Active.Id) return;
            var text = UiLanguage.Pick($"未启动游戏，请从「更多」打开结果目录核对。{error.Message}",
                "Could not launch the game. Check the result folder from More.");
            AppendLog(text);
            if (!ViewingRunning) SetIdleStatus(text);
        }
        finally
        {
            _playingCopies.Remove(copy.Folder);
            if (!_shuttingDown) UpdateButtons();
        }
    }
}
