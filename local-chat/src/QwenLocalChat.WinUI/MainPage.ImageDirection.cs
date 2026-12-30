using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static ImageDirection ReadingAngle(ImageMaterial[] materials) => new(
        "从两人身后上方越肩俯拍，前景是两人的后脑和肩，画面中心看见手与信纸",
        "打开的一张信纸，平放在胸前下方","纸面向上斜朝读信的两人，纸顶远离两人，字在两人眼中正立",
        "两人并肩低头共读，手指自然捏住信纸边缘","肩膀在两侧，手指不挡住信中文字",
        materials.Where(m => m.Kind == MaterialKind.Person).Select((m,i) =>
            new ImagePosition(m.Id,i == 0 ? "左侧" : i == 1 ? "右侧" : "中间","手里的信纸")).ToArray());

    private async Task DirectPictureAsync(ImageSession task)
    {
        var edited = await EditDirectionAsync(task,task.DraftPlan);
        if (edited != null) UpdatePlan(task,edited);
    }

    private async Task<ImagePlan?> EditDirectionAsync(ImageSession task,ImagePlan plan)
    {
        if (plan.Area != null)
        {
            SetImageStatus(ArtText("局部修正保持原机位。要换机位，请点选区改为整图重画。","Local edits keep the camera. Choose Redraw whole image to reframe."));
            return null;
        }
        var actors = plan.Materials.Where(m => m.Kind == MaterialKind.Person).ToArray();
        var body = new StackPanel { Spacing = 9 };
        var preset = ImageChoice(ArtText("先选画面意图，再微调","Start with an intention"),"ArtIntent",[
            ("custom",ArtText("自己安排","Custom")),("read",ArtText("共同读信 · 肩后俯拍","Reading · over the shoulder")),
            ("reaction",ArtText("看读者反应 · 正面","Reaction · front")),("show",ArtText("有意向观众展示","Showing the viewer")),
            ("map",ArtText("一起看地图","Sharing a map")),("phone",ArtText("低头看手机","Checking a phone")),
            ("photo",ArtText("给同伴拍照","Taking a portrait")),("pass",ArtText("递出与接住","Handing something over"))],"custom");
        body.Children.Add(preset);
        var camera = ImageField("ArtAngle",ArtText("从哪里看","Camera"));
        camera.PlaceholderText = ArtText("如 从门外平视，或从桌面上方俯拍","e.g. above the table");
        body.Children.Add(camera);
        var diagram = new Grid { ColumnSpacing = 4 };
        var spots = new List<TextBlock>();
        for (var i = 0; i < 3; i++)
        {
            diagram.ColumnDefinitions.Add(new());
            var cell = ArtNote("");
            cell.TextAlignment = TextAlignment.Center;
            spots.Add(cell);
            var tile = new Border { BorderBrush = (Brush)Application.Current.Resources["StrongBorderBrush"], BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(6), Padding = new Thickness(4,8,4,8), Child = cell };
            Grid.SetColumn(tile,i);
            diagram.Children.Add(tile);
        }
        if (actors.Length > 0) body.Children.Add(diagram);
        var positions = new List<(ImageMaterial Person, ComboBox Place, TextBox Gaze)>();
        string[] locations = ["左侧","中间","右侧","左前方","右前方","左后方","右后方"];
        string[] english = ["Left","Center","Right","Front left","Front right","Back left","Back right"];
        void Draw()
        {
            var names = new[]{new List<string>(),new List<string>(),new List<string>()};
            foreach (var row in positions)
            {
                var p = ChoiceKey(row.Place);
                names[p.StartsWith("左") ? 0 : p.StartsWith("右") ? 2 : 1].Add(row.Person.Name);
            }
            for (int i=0; i<spots.Count; i++) spots[i].Text = names[i].Count == 0 ? "·" : string.Join("\n",names[i]);
        }
        foreach (var m in actors)
        {
            var place = ImageChoice(m.Name,"ArtPlace"+positions.Count,locations.Select((p,i) => (p,ArtText(p,english[i]))),"中间");
            var gaze = ImageField("ArtGaze"+positions.Count,ArtText("看向","Looking at"));
            place.SelectionChanged += (_,_) => Draw();
            positions.Add((m,place,gaze));
            body.Children.Add(ArtPair(place,gaze));
        }
        if (positions.Count >= 2) body.Children.Add(ArtCommand("ArtSwap",ArtText("互换前两人的站位","Swap the first two positions"),() =>
        {
            var first = positions[0].Place;
            var second = positions[1].Place;
            var index = first.SelectedIndex;
            first.SelectedIndex = second.SelectedIndex;
            second.SelectedIndex = index;
        }));
        var prop = ImageField("ArtProp",ArtText("道具","Prop"));
        var facing = ImageField("ArtFacing",ArtText("哪一面朝谁","Facing"));
        var interaction = ImageField("ArtInteraction",ArtText("谁递谁接、手怎么放","Hands and interaction"));
        var occlusion = ImageField("ArtOcclusion",ArtText("谁在前面，挡住哪里","Foreground and occlusion"));
        foreach (var field in new[]{camera,prop,facing,interaction,occlusion}) field.TextWrapping = TextWrapping.Wrap;
        body.Children.Add(ArtPair(prop,facing));
        body.Children.Add(interaction);
        body.Children.Add(occlusion);
        body.Children.Add(ArtNote(ArtText("示意图会变成文字指令。换机位会整幅重新构图，站位和手部需要看图核对。",
            "The diagram sends text directions. Reframing redraws the scene. Check positions and hands.")));
        void Apply(ImageDirection value)
        {
            camera.Text = value.Camera;
            prop.Text = value.Prop;
            facing.Text = value.Facing;
            interaction.Text = value.Interaction;
            occlusion.Text = value.Occlusion;
            foreach (var row in positions)
            {
                var p = value.Positions.FirstOrDefault(p => p.Id == row.Person.Id);
                row.Place.SelectedIndex = p == null ? positions.IndexOf(row) switch { 0 when actors.Length > 1 => 0, 1 => 2, _ => 1 }
                    : Math.Max(0, Array.IndexOf(locations,p.Place));
                row.Gaze.Text = p?.Gaze ?? "";
            }
            Draw();
        }
        ImageDirection Free() => new("","","","","",[]);
        Apply(plan.Direction ?? Free());
        preset.SelectionChanged += (_,_) =>
        {
            var read = ReadingAngle(actors);
            var key = ChoiceKey(preset);
            ImagePosition[] Look(string target, string? second = null) => read.Positions.Select((p,i) =>
                p with { Gaze = i == 1 && second != null ? second : target }).ToArray();
            Apply(key switch
            {
                "read" => read,
                "reaction" => read with { Camera = "从正面拍下读信人的表情，画面下沿只见纸背", Facing = "有字的一面朝读信者，背面朝镜头", Occlusion = "纸不挡脸" },
                "show" => new("面对展示者平视","照片","展示面正对镜头","举到胸前展示给观众","手指只握边缘",Look("镜头")),
                "map" => new("从肩后上方越肩俯拍","展开的地图","正面朝上，地名对看图者正立","一人展开，另一人指向路线","手不遮住终点",Look("地图上的路线")),
                "phone" => new("越肩向下看","手机","屏幕朝操作者","一手握住手机，一手轻点屏幕","手指不挡住屏幕中心",Look("手机屏幕")),
                "photo" => new("侧面拍下摄影者和被摄者","相机","镜头朝被摄者，取景器朝摄影者","左边的人举起相机给右边的人拍照","两人间留出取景空间",Look("取景器","相机镜头")),
                "pass" => new("平视侧拍","信封","横放在两人之间","左边的人伸手递出，右边的人刚刚接住","两手分别捏住两端，不重叠",Look("对方的手")),
                _ => Free()
            });
        };
        var dialog = ArtDialog("Camera",ArtText("站位与镜头","Camera & gaze"),body,ArtText("确定镜头","Set camera"));
        if (plan.Direction != null) dialog.SecondaryButtonText = ArtText("移除镜头","Clear");
        var result = await dialog.ShowAsync();
        if (result == ContentDialogResult.None || !OwnsImage(task)) return null;
        var direction = new ImageDirection(camera.Text.Trim(),prop.Text.Trim(),facing.Text.Trim(),interaction.Text.Trim(),
            occlusion.Text.Trim(),positions.Select(p => new ImagePosition(p.Person.Id,ChoiceKey(p.Place),p.Gaze.Text.Trim())).ToArray());
        return plan with { Direction = result == ContentDialogResult.Secondary || direction.Describe(actors).Length == 0 ? null : direction };
    }
}
