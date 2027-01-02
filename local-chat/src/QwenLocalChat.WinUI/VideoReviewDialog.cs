using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

/// <summary>Local observations are review cues. The viewer decides whether a take needs changing.</summary>
internal sealed class VideoReviewDialog : ContentDialog
{
    public double? Position { get; private set; }
    public string? ReshootPrompt { get; private set; }

    public VideoReviewDialog(VideoReview result, VideoFilmPlan? film)
    {
        Style = (Style)Application.Current.Resources["ProductDialogStyle"];
        DialogAppearance.AllowPreviewDismiss(this);
        Title = Pick("回看成片", "Review video");
        CloseButtonText = Pick("关闭", "Close");
        AutomationProperties.SetAutomationId(this,"VideoReviewDialog");
        var body = new StackPanel { Spacing = 10, MaxWidth = 418 };
        Content = new ScrollViewer
        {
            Style = (Style)Application.Current.Resources["FormScrollViewerStyle"],
            Content = body,
            MaxHeight = 410,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled
        };
        void Info(string message,string id)
        {
            var text = new TextBlock { Text = message, Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], IsTextSelectionEnabled = true };
            AutomationProperties.SetAutomationId(text,id);
            body.Children.Add(text);
        }
        var audio = result.HasAudio ? Pick("有音轨","Audio track") : Pick("无音轨","No audio track");
        if (result.AudioCheckPending) audio += Pick(" · 音量未复查", " · Audio level not rechecked");
        Info($"{result.Width}×{result.Height} · {result.Fps:0.##} fps · {result.DurationSeconds:0.###} s\n" +
            Pick($"已逐帧检查 {result.Frames} 帧 · {audio}", $"Checked {result.Frames} frames · {audio}"),"VideoReviewSummary");
        if (result.HasAudio && result.AudioPeakSeconds is { } peakAt && double.IsFinite(peakAt))
        {
            var value = Math.Max(0, result.Peak);
            var db = value > 0 ? (20 * Math.Log10(value)).ToString("0.0") + " dBFS" : Pick("静音", "silence");
            var peak = new Button { Content = Pick($"音频采样峰值 {db}  {peakAt:0.###} 秒，点此回听", $"Sample peak {db}  {peakAt:0.###} s  listen"),
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"], HorizontalAlignment = HorizontalAlignment.Stretch };
            AutomationProperties.SetAutomationId(peak, "VideoReviewAudioPeak");
            peak.Click += (_, _) => { Position = Math.Clamp(peakAt, 0, Math.Max(0,result.DurationSeconds-1/Math.Max(1,result.Fps))); Hide(); };
            body.Children.Add(peak);
            Info(Pick("采样峰值不能判断听感、语音内容或声画是否对应。", "Sample peak does not judge loudness, speech or audio sync."), "VideoReviewAudioPeakNote");
        }
        if (result.SubjectChecks > 0)
        {
            var subject = result.Subject switch
            {
                "person" => Pick("人物","people"), "cat" => Pick("猫","cat"), "dog" => Pick("狗","dog"),
                "bird" => Pick("鸟","bird"), _ => Pick("主体","subject")
            };
            Info(Pick($"抽查 {result.SubjectChecks} 帧，{result.SubjectVisible} 帧认全{subject}。远景、暗光和遮挡可能漏检。",
                $"Expected count ({subject}) in {result.SubjectVisible}/{result.SubjectChecks} samples. Distance, low light or obstructions can hide details."),
                "VideoReviewSubjects");
        }
        if (result.PoseSamples > 0)
            Info(Pick($"抽查 {result.PoseSamples} 帧肢体，其中 {result.FootSamples} 帧识别到双脚。遮挡和出画时可能漏检。",
                $"Pose sampled in {result.PoseSamples} frames, both feet found in {result.FootSamples}. Occlusions can hide defects."),"VideoReviewPose");
        else if (result.PoseStatus!=null)
            Info(Pick("没有足够的可靠姿态数据，请人工核对肢体和落脚。",
                "Insufficient pose data. Check limbs and foot contact manually."),"VideoReviewPose");
        if (result.FaceFrames > 0)
            Info(Pick($"抽查 {result.FaceFrames} 帧，最多识别到 {result.MaximumFaces} 张脸。侧脸可能漏检。",
                $"Up to {result.MaximumFaces} faces detected in {result.FaceFrames} samples. Profiles and occlusions can be missed."),"VideoReviewFaces");
        if (result.AudioCheckPending)
            Info(Pick("保留了上次的画面检查。请检查本机视频组件，再打开这里复查音量。",
                "Showing earlier picture checks. Check your local video tools and reopen to recheck the audio level."), "VideoReviewRetryAudio");
        else if (result.Issues.All(f=>f.Code=="cut"))
            Info(Pick("暂未发现明显的画面或音轨异常。请再看一遍动作和细节是否符合要求。",
                "No obvious picture or audio issues detected. Check that the action and details match your request."),"VideoReviewNormal");
        if (film is { Scenes.Length: > 1 })
        {
            var issue = result.Issues.Where(f => f.Code is "motion-break" or "unstable-detail" or "limb-break" or "foot-slide")
                .OrderBy(f => f.Seconds).FirstOrDefault();
            var shot = issue is null ? 1 : film.ShotAt(issue.Seconds);
            Info(Pick("选中要修改的一镜。填入后可补充动作，生成时保留其他镜头和原版。",
                "Choose one shot. You can add directions before generating. Other shots and the original version are retained."),"VideoReviewRetake");
            var choices = new ComboBox { HorizontalAlignment = HorizontalAlignment.Stretch };
            AutomationProperties.SetName(choices, Pick("选择要重拍的镜头", "Select a shot to retake"));
            AutomationProperties.SetAutomationId(choices, "VideoReviewReshootPicker");
            for (int i = 0; i < film.Scenes.Length; i++)
            {
                var scene = film.Scenes[i];
                var label = Pick($"第 {i + 1} 镜 · {scene.Seconds:0.#} 秒　", $"Shot {i + 1} · {scene.Seconds:0.#} s   ");
                choices.Items.Add(new ComboBoxItem { Tag = (i + 1).ToString(), Content = new TextBlock {
                    MaxWidth = 324, TextTrimming = TextTrimming.CharacterEllipsis, Text = label + scene.Action } });
            }
            choices.SelectedIndex = Math.Clamp(shot - 1, 0, film.Scenes.Length - 1);
            body.Children.Add(choices);
            var reshoot = new Button
            {
                Content = Pick("填入单镜重拍要求", "Prepare retake"),
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"]
            };
            AutomationProperties.SetAutomationId(reshoot, "VideoReviewReshootShot");
            reshoot.Click += (_, _) =>
            {
                if (choices.SelectedIndex < 0) return;
                shot = choices.SelectedIndex + 1;
                ReshootPrompt = Pick($"只重拍第{shot}镜，", $"Reshoot shot {shot}, ");
                Hide();
            };
            body.Children.Add(reshoot);
        }
        if (result.Issues.Length > 0)
            Info(Pick("点时间可暂停回看，核对后再决定是否修改。",
                "Select a time to pause and review the frame."),"VideoReviewHelp");
        var index = 0;
        static int Priority(VideoFlag issue) => issue.Code switch
        {
            "black" or "flash" or "timing" or "quiet" or "audio-timing" or "missing-audio" or "unexpected-audio" => 0,
            "cut" or "appearance" or "hands" or "occlusion" or "face-review" => 2,
            _ => 1
        };
        foreach (var issue in result.Issues.OrderBy(Priority).ThenBy(f=>f.Seconds))
        {
            var seconds = Math.Clamp(issue.Seconds,0, Math.Max(0,result.DurationSeconds-1/Math.Max(1,result.Fps)));
            var label = $"{(int)(seconds/60):00}:{seconds%60:00.00}   {Explain(issue,film)}";
            var button = new Button { Style = (Style)Application.Current.Resources["ToolbarButtonStyle"], Content = new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = label },
                HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Left,
                Padding = new Thickness(10,7,10,7), MinHeight = 38 };
            AutomationProperties.SetName(button,label);
            AutomationProperties.SetAutomationId(button,$"VideoReviewPoint{index++}");
            button.Click += (_,_) => { Position = seconds; Hide(); };
            body.Children.Add(button);
        }
    }

    private static string Explain(VideoFlag issue,VideoFilmPlan? film)
    {
        var number = film?.ShotAt(issue.Seconds) ?? 1;
        var shot = film is { Scenes.Length: > 1 } ? Pick($"第 {number} 镜，", $"Shot {number}. ") : "";
        return issue.Code switch
        {
            "cut" => Pick($"第 {number} 镜开始，核对主体外观和衔接", $"Shot {number} starts. Check appearance and continuity"),
            "camera" => Pick("背景有明显位移，检查固定机位是否晃动","Background shift. Check for camera shake"),
            "direction" => Pick("主要运动可能与要求反向，核对主体方向","Check movement direction against your request"),
            "black" => Pick($"画面接近全黑约 {issue.Value:0.##} 秒",$"Nearly black for {issue.Value:0.##} s"),
            "flash" => Pick("亮度突变后迅速恢复，检查闪帧","Brief brightness change. Check for a flash"),
            "limb-break" => shot + Pick("肢体疑似变形，检查相邻帧的关节和轮廓","Possible limb distortion. Compare joints and outlines in adjacent frames"),
            "foot-slide" => shot + Pick("落脚后疑似滑动，请对照地面纹理回看","Possible foot sliding. Compare contact with the ground texture"),
            "motion-break" => shot + Pick("局部画面疑似跳动。对照前后帧检查轮廓和接触位置，可试着放慢动作",
                "Possible local jump. Compare outlines and contact points in adjacent frames. Try slowing the action"),
            "unstable-detail" => shot + Pick("细节持续闪动，检查轮廓和背景是否变形。可减少同时发生的动作",
                "Persistent shimmer. Check outlines and background distortion. Try fewer actions at once"),
            "freeze" => Pick($"画面约 {issue.Value:0.##} 秒没有明显变化，检查动作",$"Little change for {issue.Value:0.##} s. Check movement"),
            "timing" => Pick("视频帧时间不连续，检查是否卡顿","Irregular frame times. Check for stutter"),
            "quiet" => Pick("音轨几乎无声，检查音量","Very quiet audio. Check volume"),
            "audio-timing" => Pick("音轨与画面起止时间有偏差，检查同步","Audio and video times differ. Check sync"),
            "missing-audio" => Pick("未读到预期的音轨","Expected audio track missing"),
            "unexpected-audio" => Pick("请求了静音，文件仍有音轨","Mute requested but an audio track is present"),
            "subject-gap" => Pick("连续多帧没认全主体，检查远景、出画或遮挡","Check distance, occlusion or a subject leaving the frame"),
            "subject-unknown" => Pick("抽查画面未认全预期主体，请核对数量和取景","Could not verify the expected subjects. Check count and framing"),
            "faces" => Pick($"这一帧识别到 {issue.Value:0} 张脸，核对人数和遮挡",$"{issue.Value:0} faces detected. Check count and occlusion"),
            "face-review" => Pick("未能自动计数，核对人数和面部变化","Face count unavailable. Check people and faces"),
            "appearance" => Pick("核对人物五官和外观是否连贯","Check facial details and appearance"),
            "hands" => Pick("核对手指和持物动作","Check fingers and object handling"),
            "occlusion" => Pick("按描述抽查遮挡。核对前后位置和动作，必要时写明谁挡住谁",
                "Occlusion requested. Check depth and motion. Specify which object passes in front if needed"),
            _ => Pick("检查画面和声音","Check picture and sound")
        };
    }
}
