using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private IEnumerable<string?>? LinkedDraftScopes(WorkspaceKind area) => area switch
    {
        WorkspaceKind.Image => _images?.Sessions.Select(s => s.ApiScopeId),
        WorkspaceKind.Video => VideoPanel?.Sessions.Select(s => s.ApiScopeId),
        WorkspaceKind.Hanhua => HanhuaPanel?.Sessions.Select(s => s.ApiScopeId),
        _ => null
    };

    // Keep confirmation inside the existing scrollable dialog. Never nest modal windows.
    private sealed class WorkspaceApiTrials
    {
        private enum ActionKind { Generate, Edit, Query, End }
        private readonly ChatApiStore _store;
        private readonly WorkspaceKind _area;
        private readonly Func<ChatApiConnection> _preview;
        private readonly Func<ChatApiProfile?> _saved;
        private readonly Func<string> _identity;
        private readonly Action<string> _show;
        private readonly Action<ApiTrialReceipt> _receive;
        private readonly Action _stopLookup;
        private readonly Button _fetch;
        private readonly Button _local = WorkspaceApiButton("Check", Pick("检查 API 格式", "Check API format"));
        private readonly Button _send = WorkspaceApiButton("Try", Pick("试发…", "Test…"));
        private readonly Button _edit = WorkspaceApiButton("TryEdit", Pick("试改图…", "Test edit…"));
        private readonly Button _end = WorkspaceApiButton("EndTrial", Pick("结束试发跟踪…", "End tracking…"));
        private readonly Button _stop = WorkspaceApiButton("Stop", Pick("停止等待", "Stop waiting"));
        private readonly Button _cancel = WorkspaceApiButton("CancelTrial", Pick("取消测试", "Cancel test"));
        private readonly Button _confirm = WorkspaceApiButton("ConfirmTrial", "");
        private readonly TextBlock _caption = Identify(ChatNote(""), "WorkspaceApiTrialCaption");
        private readonly StackPanel _confirmation = new() { Spacing = 8, Visibility = Visibility.Collapsed };
        private ActionKind? _armed;
        private CancellationTokenSource? _current;
        private bool _listing;
        private VideoTrialState _video;
        internal bool Running => _current != null;

        internal WorkspaceApiTrials(WorkspaceKind area, ChatApiStore store, Button fetch, StackPanel form,
            Func<ChatApiConnection> preview, Func<ChatApiProfile?> saved, Func<string> identity,
            Action<string> show, Action<ApiTrialReceipt> receive, Action stopLookup)
        {
            (_area, _store, _fetch, _preview, _saved, _identity, _show, _receive, _stopLookup) =
                (area, store, fetch, preview, saved, identity, show, receive, stopLookup);
            form.Children.Add(new ChipWrapPanel { Children = { _local, fetch, _send, _edit, _end, _stop } });
            _confirmation.Children.Add(_caption);
            _confirmation.Children.Add(new ChipWrapPanel { Children = { _cancel, _confirm } });
            form.Children.Add(_confirmation);
            _edit.Visibility = area == WorkspaceKind.Image ? Visibility.Visible : Visibility.Collapsed;
            if (area == WorkspaceKind.Image) _send.Content = Pick("试生图…", "Test generation…");
            if (area == WorkspaceKind.Hanhua) _send.Content = Pick("试译两句…", "Test two lines…");
            _local.Click += (_, _) => Prepare(null);
            _send.Click += (_, _) => Prepare(_video == VideoTrialState.QueryOnly ? ActionKind.Query : ActionKind.Generate);
            _edit.Click += (_, _) => Prepare(ActionKind.Edit);
            _end.Click += (_, _) => Prepare(ActionKind.End);
            _cancel.Click += (_, _) => { Disarm(); _send.Focus(FocusState.Programmatic); };
            _confirm.Click += async (_, _) => await ExecuteAsync();
            _stop.Click += (_, _) =>
            {
                if (_listing) _stopLookup();
                Invalidate();
                Refresh();
                _show(Pick("已停止等待。已发送的请求可能仍会计费，请先检查服务记录。",
                    "Stopped waiting. Submitted requests may still be billed. Check the provider before retrying."));
            };
        }

        private void Disarm()
        {
            _armed = null;
            _confirmation.Visibility = Visibility.Collapsed;
            _caption.Text = "";
        }

        internal void Invalidate()
        {
            Disarm();
            var old = _current;
            _current = null;
            old?.Cancel();
        }

        internal void Listing(bool value)
        {
            _listing = value;
            Disarm();
            SetBusy();
        }

        private void SetBusy()
        {
            var busy = _listing || Running;
            _local.IsEnabled = _fetch.IsEnabled = _edit.IsEnabled = _end.IsEnabled = !busy;
            _send.IsEnabled = !busy && _video != VideoTrialState.Unconfirmed;
            _stop.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
        }

        internal string Refresh()
        {
            string note = "";
            if (_area == WorkspaceKind.Video)
            {
                var saved = _saved();
                try { _video = saved == null ? VideoTrialState.None : _store.VideoTrial(saved); }
                catch (Exception) { _video = VideoTrialState.Unconfirmed; }
                _send.Content = _video == VideoTrialState.QueryOnly ? Pick("查试发结果…", "Check sample…") : Pick("试发视频…", "Test video…");
                _end.Visibility = _video == VideoTrialState.None ? Visibility.Collapsed : Visibility.Visible;
                note = _video switch
                {
                    VideoTrialState.QueryOnly => Pick("\n已记下试发编号，只查询和下载，不再提交。", "\nSample ID saved. Lookup and download only."),
                    VideoTrialState.Unconfirmed => Pick("\n上次试发结果未知，先向服务商核对。", "\nLast submission unconfirmed. Check the provider first."),
                    _ when saved == null => Pick("\n先保存并重新打开此连接，才能试发视频。", "\nSave and reopen this connection before testing video."),
                    _ => ""
                };
            }
            else _end.Visibility = Visibility.Collapsed;
            SetBusy();
            return note;
        }

        private void Prepare(ActionKind? kind)
        {
            if (Running || _listing) return;
            Disarm();
            try
            {
                var connection = _preview();
                var profile = connection.Profile;
                MediaApiClient.CheckSample(connection, kind == ActionKind.Edit);
                if (kind == null)
                {
                    if (_area == WorkspaceKind.Image) MediaApiClient.CheckSample(connection, edit: true);
                    _show(Pick("本机格式检查通过。未联网，账号权限和结果仍需试发。",
                        "Local format check passed. No request sent. Account and output unverified."));
                    return;
                }
                if (_area == WorkspaceKind.Video && _saved() == null)
                {
                    _show(Pick("请先保存并重新打开，确保能按原编号查询。", "Save and reopen first so you can recover the task by ID."));
                    return;
                }
                var action = kind switch
                {
                    ActionKind.End => Pick("仅移除本机试发查询入口。远端任务和费用不受影响。",
                        "Remove local sample tracking only. This won’t cancel the remote job or any charges."),
                    ActionKind.Query => Pick("仅查询原编号。若已完成，将下载样片检查文件头，随后删除样片。不会重新生成。",
                        "Query the saved ID only. If complete, download the sample, check its header and discard it. No new generation."),
                    ActionKind.Edit => Pick("上传内置测试 PNG 和固定指令，改图一次（1024 × 1024）。",
                        "Upload a built-in PNG and fixed instruction for one edit (1024 × 1024)."),
                    _ when _area == WorkspaceKind.Image => Pick("发送固定的蓝色圆形描述，生成一张 1024 × 1024 PNG。",
                        "Send a fixed blue-circle prompt for one 1024 × 1024 PNG."),
                    _ when _area == WorkspaceKind.Video => Pick("提交一次蓝色圆形移动的无声视频，2 秒、480P、16:9。单独保留试发编号。",
                        "Submit one silent clip of a moving blue circle, 2 s, 480P, 16:9. Its task ID is saved separately."),
                    _ => Pick("发送两条内置日文短句，试译为中文。", "Send two built-in Japanese lines for Chinese translation.")
                };
                var target = kind == ActionKind.Edit ? new Uri(profile.Endpoint, "edits") : profile.Endpoint;
                var destination = kind == ActionKind.Query ? target.Authority : target.AbsoluteUri;
                _caption.Text = $"{_identity()}  {profile.Model}\n{destination}\n{action}" +
                    (kind == ActionKind.End ? "" : Pick("\n可能计费。不发送稿件、文件或术语，不保存样本内容。停止等待后可能仍会计费。",
                        "\nCharges may apply even if stopped. No drafts, user files or terms are sent. Sample content is discarded."));
                _confirm.Content = kind switch
                {
                    ActionKind.End => Pick("结束跟踪", "End tracking"),
                    ActionKind.Query => Pick("仅查这一次", "Check once"),
                    _ => Pick("仅试发一次", "Send one test")
                };
                _show("");
                _armed = kind;
                _confirmation.Visibility = Visibility.Visible;
                _confirmation.StartBringIntoView();
                _cancel.Focus(FocusState.Programmatic);
            }
            catch (ArgumentException error) { _show(error.Message); }
            catch (Exception) { _show(Pick("请核对连接、模型和密钥，或重新打开。", "Check the connection, model and key or reopen the editor.")); }
        }

        private async Task ExecuteAsync()
        {
            if (_armed is not { } kind || Running || _listing) return;
            Disarm(); // consume before the first await, even if opening the target fails
            using var request = new CancellationTokenSource(TimeSpan.FromMinutes(8));
            _current = request;
            SetBusy();
            _show(Pick("等待试发结果…", "Waiting for the test result…"));
            try
            {
                var connection = _preview(); // re-read revision, route and credential
                string message;
                ApiTrialReceipt received = ApiTrialReceipt.None;
                if (_area != WorkspaceKind.Video)
                {
                    received = await MediaApiClient.SendSampleAsync(connection, kind == ActionKind.Edit, request.Token);
                    message = _area == WorkspaceKind.Image ? Pick("已收到 PNG 结构，未验证画质或尺寸。", "Received PNG structure. Quality and dimensions unverified.")
                        : Pick("收到两项译文列表，未验证译文质量。", "Received two translations. Quality unverified.");
                }
                else
                {
                    var saved = _saved() ?? throw new InvalidOperationException();
                    if (kind == ActionKind.Query)
                    {
                        var result = await _store.QueryVideoTrialAsync(saved, request.Token);
                        message = result switch
                        {
                            VideoPollStatus.Completed => Pick("已下载样片并核对 MP4 文件头，未验证播放或画质。", "Sample downloaded. MP4 header checked, playback and quality unverified."),
                            VideoPollStatus.Failed or VideoPollStatus.Expired => Pick("任务失败或已失效。已保留编号，未重新提交。", "Failed or expired. Kept the ID, no resubmission."),
                            _ => Pick("服务仍在处理，稍后可查原编号。", "Still processing. Check the same task later.")
                        };
                    }
                    else if (kind == ActionKind.End)
                    {
                        _store.EndVideoTrial(saved);
                        message = Pick("已结束本机试发跟踪。", "Local sample tracking ended.");
                    }
                    else
                    {
                        await _store.SubmitVideoTrialAsync(saved, request.Token);
                        message = Pick("已收到试发编号，稍后查询。尚未验证下载。", "Sample ID received. Check later. Download unverified.");
                    }
                }
                if (_current != request) return;
                if (received != ApiTrialReceipt.None) _receive(received);
                _show(message);
            }
            catch (Exception)
            {
                if (_current == request)
                    _show(Pick("测试未完成。请先核对服务记录和费用，未自动重试。", "Test incomplete. Check the provider and charges. No automatic retry."));
            }
            finally
            {
                if (_current == request)
                {
                    _current = null;
                    _receive(ApiTrialReceipt.None);
                }
            }
        }
    }
}
