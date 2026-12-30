using System.Text.Json;
using QwenLocalChat.Core;

internal static class StudioBoardTests
{
    private static void Check(bool ok, string msg) { if (!ok) throw new InvalidOperationException(msg); }

    public static void Run()
    {
        var caps = new VideoGenerationCapabilities(24,17,5,64,2048,32,1048576,5,30,1,40);
        object Input(char key,string action,int seconds) => new
        {
            Action=action,Seconds=seconds,OpeningFrame=new { Path=Path.GetFullPath($"{key}.png"),
                Sha256=new string(key,64),ImageId=new string(key,32),FrameId=Guid.NewGuid().ToString("N"),Caption="同名" }
        };
        var draft = JsonSerializer.Deserialize<VideoStoryboardDraft>(JsonSerializer.Serialize(new
        {
            Shots=new[]{Input('a',"两人赶到码头",5),Input('b',"她们登船读信",7)}
        }))!;
        var dir = Directory.CreateTempSubdirectory("studio-board-");
        try
        {
            var store = new VideoSessionStore(Path.Combine(dir.FullName,"video-sessions.json"));
            var workspace = new VideoSessionWorkspace();
            var active = workspace.EnsureBootstrap();
            active.StoryboardDraft = draft;
            active.DraftPrompt = draft.ToPrompt();
            store.Save(workspace);
            var copy = new VideoSessionWorkspace();
            Check(store.LoadInto(copy).Restored,"reload");
            var restored = copy.EnsureBootstrap().StoryboardDraft!;
            var moved = restored with { Shots = [restored.Shots[1],restored.Shots[0]] };
            var bound = moved.ToStory(caps)!.Bind(24);
            var planned = JsonSerializer.SerializeToElement(bound);
            var first = planned.GetProperty("Scenes")[0];
            Check(first.TryGetProperty("OpeningFrame",out var opening) && opening.GetProperty("Sha256").GetString()==new string('b',64)
                && first.GetProperty("Seconds").GetDouble()==7 && first.GetProperty("Action").GetString()=="她们登船读信",
                "scene lost the selected picture after save, reorder or binding");
            Check(!moved.ToPrompt().Contains(".png"),"asset paths in prompt");
            var translated = new CreativePiece(StudioArea.Translation,Guid.NewGuid().ToString("N"),
                "manual/"+Guid.NewGuid().ToString("N"),new string('a',64),"手工回图",Picture:new string('a',64));
            var replacement = VideoOpeningFrame.FromReturn("manual.png",translated);
            Check(replacement.Valid && replacement.ImageId == translated.Item && replacement.SourceArea == StudioArea.Translation &&
                !(replacement with { SourceArea=StudioArea.Image }).Valid,"translated frame mislabeled");
            Check(!(replacement with { ImageId="draft" }).Valid,"unverified translation id");
        }
        finally { dir.Delete(true); }
    }
}
