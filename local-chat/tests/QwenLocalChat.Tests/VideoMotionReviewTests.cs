using QwenLocalChat.Core;

internal static class VideoMotionReviewTests
{
    public static void IntentAndTiming()
    {
        static void Check(bool ok, string message)
        {
            if (!ok) throw new InvalidOperationException(message);
        }

        foreach (var text in new[] { "定格动画，小狗跑过树后", "Stop-motion animation of a dog running", "小猫起跳时故意形变" })
            Check(VideoReviewRequest.ForText(text).SkipMotionBreak, text);
        foreach (var text in new[] { "不要定格动画，小狗跑过树后", "水彩动画，小猫走路", "举起写着「定格动画」的牌子", "No stop motion, a child walks" })
            Check(!VideoReviewRequest.ForText(text).SkipMotionBreak, text);

        var film = new VideoFilmPlan("mixed", "", [
            new("小狗奔跑", "实拍小狗奔跑", 2.5),
            new("小狗跳跃", "定格动画，小狗跳跃", 1.25),
            new("猫走路", "小猫向前走", 3)
        ], new(), 24);
        var review = VideoReviewRequest.ForFilm(film);
        Check(VideoReviewRequest.ForText("小狗向右跑，中间短暂经过一根细树干后面") is
            { Occlusion:true, MidpointOcclusion:true }, "Review a specified midpoint rather than the motion peak.");
        Check(!VideoReviewRequest.ForText("开头被树挡住，中间走向镜头").MidpointOcclusion, "Keep unrelated timing separate.");
        Check(review.SkipMotionShots.SequenceEqual([1]) && !review.SkipMotionBreak, "Only skip the requested shot.");
        foreach (var text in new[] { "一位舞者表演太空步", "小狗在滑冰", "A man on a treadmill" })
            Check(VideoReviewRequest.ForText(text).SkipSlide, text);
        foreach (var text in new[] { "青年自然步行，不要滑步", "女孩举牌子「滑冰」", "A woman walking, no moonwalk" })
            Check(VideoReviewRequest.ForText(text) is { Subject: "person", SkipSlide: false }, text);
        Check(!VideoReviewRequest.ForText("无人，镜头拍摄空旷广场").SkipSlide, "Empty shot.");
        Check(VideoReviewRequest.ForFilm(film with { Scenes = [film.Scenes[0],new("冰面", "小狗滑冰", 2)] })
            .SkipSlideShots.SequenceEqual([1]), "Keep intentional gliding local to the shot.");
        Check(review.Subject == null && review.Motion, "Keep mixed subjects and the other review rules.");
        Check(film.ShotAt(2.49)==1 && film.ShotAt(2.5)==2 && film.ShotAt(4)==3, "Use real, unequal shot lengths.");
        var cap = new VideoGenerationCapabilities(24, 4, 0, 64, 1024, 32, 1024 * 1024, 5, 15, 1, 30);
        string Submitted(VideoScene scene)
        {
            var settings = new VideoGenerationSettings { Width=256, Height=256, DurationSeconds=5, Steps=10 };
            var plan = VideoCreationPlan.Build(scene.Prompt, [], settings, cap, VideoQuality.Manual, true, durationManual:true);
            return VideoCreationPrompt.Enhance(scene.Prompt, plan);
        }
        var story = VideoStory.Plan("做个15秒的视频，女孩推开门跨过门槛走到屋外，接着拿起桌上的玻璃杯，最后轻轻放下玻璃杯", cap)!;
        Check(Submitted(story.Scenes[0]).Contains("脚步") && Submitted(story.Scenes[1]).Contains("手与")
            && Submitted(story.Scenes[2]).Split("承托面").Length == 2 && !story.Scenes[2].Prompt.Contains("承托面"),
            "Add the contact cue once at submission, keeping the saved shot editable.");
        var retake = film.Complete(0,"a","1").Complete(1,"b","2").Complete(2,"c","3").Retake(1, "小狗加快脚步跑");
        var repeated = retake.Complete(0,"d","4").Retake(1, "小狗继续跑");
        Check(Submitted(repeated.Scenes[0]).Split("脚掌接地").Length == 2, "Do not repeat advice across shots and retakes.");
        Check(!Submitted(retake.Complete(0,"d","4").Retake(2, "小狗继续跑").Scenes[1]).Contains("脚掌接地"), "Keep the existing stop-motion style.");
        foreach (var command in new[] { "只重拍第3镜，动作放慢", "Reshoot shot 3, slow down the action" })
            Check(VideoEditPlanner.Plan(command,new VideoEditContext(film.Duration,true)) is
                { Kind: VideoEditIntentKind.Reshoot, ShotNumber: 3 }, "A review suggestion must target the indicated shot.");
    }
}
