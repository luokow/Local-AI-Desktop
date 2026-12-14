using QwenLocalChat.Core;

internal static class VideoEditTests
{
    public static void Run()
    {
        var ready = new VideoEditContext(5.17, true, PositionSeconds: 2.5, HasPreviousVersion: true);
        Equal(VideoEditIntentKind.Mute, VideoEditPlanner.Plan("这版静音", ready).Kind);
        Equal(true, VideoEditPlanner.NamesExistingTake("请把这版静音"));
        Equal(false, VideoEditPlanner.NamesExistingTake("这段视频拍在海边，风吹动头发"));
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("保留水声，把配乐去掉", ready).Kind);
        Equal(VideoEditReason.MixedAudio, VideoEditPlanner.Plan("保留水声，把配乐去掉", ready).Reason);
        Equal(VideoEditIntentKind.Trim, VideoEditPlanner.Plan("保留前 3 秒", ready).Kind);
        Equal(2d, VideoEditPlanner.Plan("Keep the first 2 seconds", ready).Changes!.EndSeconds!.Value);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("Keep the first 2 seconds of rain, then show the sun", ready).Kind);
        Equal(VideoEditIntentKind.Continue, VideoEditPlanner.Plan("前两秒很好，从这里接着拍，让船靠岸", ready).Kind);
        Equal(2.5, VideoEditPlanner.Plan("从这里接着拍", ready).PreserveBeforeSeconds!.Value);
        var threeSeconds = VideoEditPlanner.Plan("保留前三秒，从那里接着拍，小船靠岸", ready);
        Equal(VideoEditIntentKind.Continue, threeSeconds.Kind);
        Equal(3d, threeSeconds.ContinuationSeconds!.Value);
        Equal("小船靠岸", threeSeconds.RegenerationPrompt!);
        Equal(VideoEditIntentKind.Regenerate, VideoEditPlanner.Plan("把白天改成晚上", ready).Kind);
        Equal(VideoEditIntentKind.RestorePrevious, VideoEditPlanner.Plan("还是上一版好", ready).Kind);
        Equal(VideoEditIntentKind.Speed, VideoEditPlanner.Plan("这版人物走得太快了", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("不要放慢镜头，风筝慢慢升起", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("一只橙色纸船在水面缓缓向右漂，镜头固定，全片静音", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("风筝慢慢升起", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("镜头快速推进", ready).Kind);
        var range = VideoEditPlanner.Plan("剪辑从 1 秒到 3 秒", ready);
        Equal(VideoEditIntentKind.Trim, range.Kind);
        Equal(1d, range.Changes!.StartSeconds);
        Equal(3d, range.Changes.EndSeconds!.Value);
        var combined = VideoEditPlanner.Plan("这版静音并剪辑从 1 秒到 3 秒", ready);
        Equal(VideoEditIntentKind.Mute, combined.Kind);
        Equal(3d, combined.Changes!.EndSeconds!.Value);
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("替换音轨", ready).Kind);
        var audio = VideoEditPlanner.Plan("替换音轨", ready with { ReplacementAudioPath = "D:\\audio.wav" });
        Equal(VideoEditIntentKind.ReplaceAudio, audio.Kind);
        Equal("D:\\audio.wav", audio.Changes!.ReplacementAudioPath!);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("高山湖水，人物保持稳定，镜头固定，无配乐。", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("女孩说“这版静音”，接着向右看", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("日落下的群峰，不要背景音乐，保留鸟鸣", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("从这里可以看到远方，固定镜头。", ready).Kind);
        foreach (var fresh in new[] { "把白色猫咪改成橘猫，坐在窗边", "手持镜头防抖后跟拍跑者，夜景霓虹", "用回上一版的蓝紫配色，拍一只猫", "保留前 3 秒的雨声，随后城市亮起来" })
            Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan(fresh, ready).Kind);
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("截取4秒到1秒", ready).Kind);
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("不要把这版静音", ready).Kind);
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("换个背景音乐", ready).Kind);
        Equal(VideoEditIntentKind.RestorePrevious, VideoEditPlanner.Plan("还是上一个版本好", ready).Kind);
        var gradual = VideoEditPlanner.Plan("人物挺好的，就是走得太快了，镜头也不要晃。", ready);
        Equal(true, gradual.Changes!.Stabilize);
        Equal(0.8, gradual.Changes.Speed);
        Equal(1.25, VideoEditPlanner.Plan("这版走得太慢了", ready).Changes!.Speed);
        Equal(3d, VideoEditPlanner.Plan("只保留前三秒并静音", ready).Changes!.EndSeconds!.Value);
        Equal(true, VideoEditPlanner.Plan("只保留前三秒并静音", ready).Changes!.Mute);
        var prompt = VideoPromptComposer.Compose("白天花园，风吹动树叶，只有鸟鸣，无配乐。");
        var revise = VideoShotRevision.Apply(prompt, "把白天改成晚上");
        Equal(false, revise.Contains("白天"));
        Equal(true, revise.Contains("晚上花园"));
        Equal(VideoPromptComposer.Inspect(prompt).Sound, VideoPromptComposer.Inspect(revise).Sound);
        Equal(VideoPromptComposer.Inspect(prompt).Music, VideoPromptComposer.Inspect(revise).Music);
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("这版静音", ready with { HasAudio = false }).Kind);
    }

    private static void Equal<T>(T expected, T actual) where T : notnull
    {
        if (!EqualityComparer<T>.Default.Equals(expected, actual))
            throw new InvalidOperationException($"Expected {expected}, got {actual}.");
    }
}
