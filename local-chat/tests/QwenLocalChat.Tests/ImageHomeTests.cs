using QwenLocalChat.Core;

internal static class ImageHomeTests
{
    private static void Check(bool value, string message) { if (!value) throw new Exception(message); }
    public static void Run()
    {
        var person = new ImageMaterial(Guid.NewGuid().ToString("N"), "短发旅人", MaterialKind.Person, new string('a', 64));
        var jacket = new ImageMaterial(Guid.NewGuid().ToString("N"), "黄色雨衣", MaterialKind.Outfit, new string('a', 64), person.Id);
        var room = new ImageMaterial(Guid.NewGuid().ToString("N"), "书房", MaterialKind.Scene, new string('b', 64), Description: "深夜台灯");
        var radio = new ImageMaterial(Guid.NewGuid().ToString("N"), "收音机", MaterialKind.Object, new string('c', 64));
        var own = ImageHome.Draft(ImageHomeContinuation.Next, "末班渡船", [person, jacket, room, radio], true);
        var scene = ImageHome.Draft(ImageHomeContinuation.Scene, "书房收音机", [room, radio], true);
        Check(!own.Contains("黄色雨衣") && !own.Contains("短发旅人"), "home baked cancellable wardrobe into the editable text");
        var study = ImageHome.Draft(ImageHomeContinuation.View,"书房里的老收音机",[],true);
        Check(study.Contains("收音机") && !study.Contains("人物"), "room angle inherited people");
        Check(scene.Contains("书房") && scene.Contains("移除人物"), "scene-only continuation lost its actual context");
        var source = new ImageSession { Id = Guid.NewGuid().ToString("N"), State=ImageState.Completed,
            Result = new(1, 1, new string('d',64)), Plan = new() { Materials = [person,jacket,room,radio] } };
        var setting = ImageHome.Continue(source,ImageHomeContinuation.Scene);
        Check(setting.Canvas == null && setting.Materials.SequenceEqual([room]),"scene imported a bystander or object");
        var cast = ImageHome.Continue(source,ImageHomeContinuation.Next);
        Check(cast.Canvas == null && cast.Materials.Length == 4 && cast.Prepare(own).Input!.References.Length==3,"cast references lost or old picture carried");
        Check(!cast.SelectMaterials([person,room,radio],true).Prepare(own).Prompt.Contains("黄色雨衣"),"cancelled home outfit survived");
        var distinct = jacket with { Sha256 = new string('e',64) };
        source.Continuity = [person,distinct,room,radio];
        Check(ImageHome.Continue(source,ImageHomeContinuation.View).Prepare("回望").Input!.References.Length == 4,
            "four existing references cannot start a view");
        source.Continuity = [person,jacket];
        Check(ImageHome.Continue(source,ImageHomeContinuation.Scene).Prepare("空码头").Input == null,
            "scene-only silently included the cast");
        source.Continuity = [];
        Check(ImageHome.Continue(source,ImageHomeContinuation.World).Canvas?.Id == source.Id,"missing visual source for free work");
        foreach (var topic in new[] { "地铁站台等车","耳机商品单品","旧书架已搬空","几个几何图案，抽象的色带","platform at a metro station" })
            foreach (var action in Enum.GetValues<ImageHomeContinuation>())
            {
                var suggestion = ImageHome.Draft(action,topic,[],true);
                Check(!new[] { "渡","码头","读信","船","海风","书房","信封","信纸","旅人","汽笛" }.Any(suggestion.Contains),
                    "unexpected story for " + topic + " / " + suggestion);
            }
        foreach (var action in Enum.GetValues<ImageHomeContinuation>())
            Check(!ImageHome.Draft(action,"移除收音机，桌面只留一束花",[radio],true).Contains("收音机"),"restored a removed object");
        Check(ImageHome.Draft(ImageHomeContinuation.Next,"耳机商品单品",[],true).Contains("橱窗"),"product lighting not offered");
        Check(!ImageHome.Draft(ImageHomeContinuation.Scene,"地铁站台等车",[],true).Contains("原来"),"promised a missing spatial reference");
        foreach (bool zh in new[] { true,false })
            Check(Enum.GetValues<ImageHomeContinuation>().Select(x => ImageHome.Draft(x,"bookshop",[radio],zh)).Distinct().Count()==4,"actions not distinct");
    }
}
