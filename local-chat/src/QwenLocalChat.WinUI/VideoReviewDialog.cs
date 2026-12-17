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

    public VideoReviewDialog(VideoReview result, VideoFilmPlan? film)
    {
        Title = Pick("回看成片", "Review video");
        CloseButtonText = Pick("关闭", "Close");
        AutomationProperties.SetAutomationId(this,"VideoReviewDialog");
        var body = new StackPanel { Spacing = 10, MaxWidth = 418 };
        Content = new ScrollViewer { Content = body, MaxHeight = 410, VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
        void Info(string message,string id)
        {
            var text = new TextBlock { Text = message, TextWrapping = TextWrapping.Wrap, FontSize = 14, IsTextSelectionEnabled = true };
            AutomationProperties.SetAutomationId(text,id);
            body.Children.Add(text);
        }
        var audio = result.HasAudio ? Pick("有音轨","Audio track") : Pick("无音轨","No audio track");
        Info($"{result.Width}×{result.Height} · {result.Fps:0.##} fps · {result.DurationSeconds:0.###} s\n" +
            Pick($"已逐帧检查 {result.Frames} 帧 · {audio}", $"Checked {result.Frames} frames · {audio}"),"VideoReviewSummary");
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
        if (result.FaceFrames > 0)
            Info(Pick($"抽查 {result.FaceFrames} 帧，最多识别到 {result.MaximumFaces} 张脸。侧脸可能漏检。",
                $"Up to {result.MaximumFaces} faces detected in {result.FaceFrames} samples. Profiles and occlusions can be missed."),"VideoReviewFaces");
        if (result.Issues.All(f=>f.Code=="cut"))
            Info(Pick("暂未发现明显的画面或音轨异常。请再看一遍动作和细节是否符合要求。",
                "No obvious picture or audio issues detected. Check that the action and details match your request."),"VideoReviewNormal");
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
            var button = new Button { Content = new TextBlock { Text = label, TextWrapping = TextWrapping.Wrap },
                HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Left,
                Padding = new Thickness(10,7,10,7), MinHeight = 38 };
            AutomationProperties.SetName(button,label);
            AutomationProperties.SetAutomationId(button,$"VideoReviewPoint{index++}");
            button.Click += (_,_) => { Position = seconds; Hide(); };
            body.Children.Add(button);
        }
        if (film is { Scenes.Length: > 1 })
            Info(Pick("想改其中一镜，可在输入框写「只重拍第二镜，动作放慢」。其他镜头会保留。",
                "To change one shot, try “Reshoot shot 2 with slower movement”. The other shots are kept."),"VideoReviewRetake");
    }

    private static string Explain(VideoFlag issue,VideoFilmPlan? film)
    {
        var number = film == null ? 1 : film.Cuts.Count(c=>c<=issue.Seconds+.001)+1;
        return issue.Code switch
        {
            "cut" => Pick($"第 {number} 镜开始，核对主体外观和衔接", $"Shot {number} starts. Check appearance and continuity"),
            "camera" => Pick("背景有明显位移，检查固定机位是否晃动","Background shift. Check for camera shake"),
            "direction" => Pick("主要运动可能与要求反向，核对主体方向","Check movement direction against your request"),
            "black" => Pick($"画面接近全黑约 {issue.Value:0.##} 秒",$"Nearly black for {issue.Value:0.##} s"),
            "flash" => Pick("亮度突变后迅速恢复，检查闪帧","Brief brightness change. Check for a flash"),
            "unstable-detail" => Pick("细节持续闪动，回看动作轮廓和背景是否变形","Persistent shimmer. Check moving outlines and background distortion"),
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
            "occlusion" => Pick("核对遮挡前后的动作是否连贯","Check motion through occlusion"),
            _ => Pick("检查画面和声音","Check picture and sound")
        };
    }
}
