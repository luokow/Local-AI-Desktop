using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // Both dialogs operate on the same private staging area. The file and
    // model-facing snapshot are committed only by Apply in the outer dialog.
    private sealed record MaterialTrial(ImageMaterial[] Selected, bool Carry, ImageMaterial? Save);

    private async Task<BitmapImage?> MaterialPreviewAsync(ImageMaterial m, Dictionary<string,byte[]> staged, int width)
    {
        if (m.TextOnly) return null;
        if (!staged.TryGetValue(m.Sha256,out var bytes))
            return await ReadArtAsync(_imageStore!.AssetPath(m.Sha256),m.Sha256,width);
        using var memory = new MemoryStream(bytes);
        using var input = memory.AsRandomAccessStream();
        var bitmap = new BitmapImage { DecodePixelWidth = width };
        await bitmap.SetSourceAsync(input);
        return bitmap;
    }

    private static string UniqueMaterialName(ImageMaterial item, IEnumerable<ImageMaterial> list) =>
        list.Any(other => other.Id != item.Id && item.Name == other.Name && item.Kind == other.Kind)
            ? item.Name + " · " + item.Id[..6] : item.Name;

    private async Task<MaterialTrial?> TryMaterialAsync(ImageSession task, ImageMaterial item,
        ImageMaterial[] available, ImageMaterial[] active, Dictionary<string,byte[]> staged, bool carry)
    {
        var person = item.Kind == MaterialKind.Person ? item : available.FirstOrDefault(m =>
            m.Kind == MaterialKind.Person && m.Id == item.PersonId);
        var title = person == null ? MaterialLabel(item.Kind) : ArtText("定妆与衣橱","Looks & wardrobe");
        var body = new StackPanel { Spacing = 8 };
        var original = active.FirstOrDefault(m => m.Id == item.Id) ?? item;
        var working = active.Contains(original) ? active : ImagePlan.AddTo(active,[original]);
        if (person != null && !working.Any(m => m.Id == person.Id)) working = ImagePlan.AddTo(working,[person]);
        var portraits = new Dictionary<string,BitmapImage?>();
        var related = person == null ? Array.Empty<ImageMaterial>() :
            available.Where(m => m.PersonId == person.Id && m.Kind is MaterialKind.Outfit or MaterialKind.PersonView).ToArray();
        foreach (var m in related.Append(person ?? item).Append(item).DistinctBy(m => m.Id))
        {
            try { portraits[m.Id] = await MaterialPreviewAsync(m,staged,384); }
            catch (Exception) { portraits[m.Id] = null; }
        }
        if (!OwnsImage(task)) return null;
        FrameworkElement Portrait(ImageMaterial m, double height)
        {
            var panel = new StackPanel { Spacing = 4 };
            if (portraits[m.Id] is { } source)
                panel.Children.Add(new Image { Source = source, Stretch = Stretch.Uniform, Height = height });
            else panel.Children.Add(ArtNote(m.TextOnly ? ArtText("文字资料","Text") : ArtText("原图不可用","Picture unavailable")));
            panel.Children.Add(ArtNote(UniqueMaterialName(m,available)));
            return panel;
        }
        var outfit = new Grid();
        if (person != null)
            body.Children.Add(ArtPair(Portrait(person,156),outfit));
        else body.Children.Add(Portrait(item,186));
        var summary = ArtNote("","ArtLookState");
        body.Children.Add(summary);
        var options = new List<(ImageMaterial Item,CheckBox Check)>();
        var description = ImageField("ArtMaterialDescription", ArtText("这次的" + MaterialLabel(item.Kind) + "细节","Details for this " + MaterialLabel(item.Kind).ToLowerInvariant()));
        description.TextWrapping = TextWrapping.Wrap;
        description.AcceptsReturn = true;
        description.MaxHeight = 120;
        description.Text = original.Description ?? "";
        description.PlaceholderText = item.Kind switch
        {
            MaterialKind.Scene => ArtText("把书房的木窗改成落地窗","Replace the wooden window with floor-to-ceiling glass"),
            MaterialKind.Object => ArtText("收音机的旋钮换成黄铜","Use brass knobs on the radio"),
            MaterialKind.Outfit => ArtText("袖口挽起，露出手表","Roll up the sleeves to show the watch"),
            _ => ArtText("这次要保留或改变什么","What should change or stay the same?")
        };
        var scopes = new List<(string,string)>
        {
            ("once",ArtText("只改这张","Only this picture")),
            ("next",ArtText("这张和后续新稿","This picture and future drafts"))
        };
        if (!item.TextOnly) scopes.Add(("save",ArtText("只试这张，另存一份素材","Try once and save a copy")));
        var scope = ImageChoice(ArtText("本次选材的作用范围","Use this selection for"),"ArtTrialScope",scopes,carry ? "next" : "once");
        var replace = ChatCheck("ArtReplaceLook",ArtText("换成文字造型，不用旧衣参考","Replace outfit with text"),false);
        var replacement = ImageField("ArtNewLook",ArtText("新的整套造型","New outfit"));
        replacement.PlaceholderText = ArtText("黄色雨衣、深蓝长裤、白色球鞋","Yellow raincoat, navy trousers and white sneakers");
        replacement.TextWrapping = TextWrapping.Wrap;
        replacement.MaxLength = 160;
        replacement.Visibility = Visibility.Collapsed;
        var copyName = ImageField("ArtTrialName",ArtText("新素材名称","New material name"));
        copyName.MaxLength = 60;
        copyName.Text = item.Name.Length > 54 ? item.Name[..54] : item.Name;
        copyName.Text += ArtText(" · 新版"," · v2");
        copyName.Visibility = Visibility.Collapsed;
        scope.SelectionChanged += (_,_) => copyName.Visibility = ChoiceKey(scope) == "save" ? Visibility.Visible : Visibility.Collapsed;
        void Refresh()
        {
            var look = person == null ? null : working.FirstOrDefault(m => m.Kind == MaterialKind.Outfit && m.PersonId == person.Id);
            if (person != null)
            {
                outfit.Children.Clear();
                if (look == null || look.Sha256 == person.Sha256)
                {
                    var state = new StackPanel { Spacing = 8, VerticalAlignment = VerticalAlignment.Center };
                    state.Children.Add(ArtNote(ArtText("当前造型","Current look")));
                    state.Children.Add(new TextBlock { Text = look?.Name ?? ArtText("未指定","None"), TextWrapping = TextWrapping.Wrap,
                        FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
                    if (look != null) state.Children.Add(ArtNote(look.Description ?? ArtText("与定妆共用一张图","Same image as portrait")));
                    outfit.Children.Add(state);
                }
                else outfit.Children.Add(Portrait(look,156));
                var angles = working.Count(m => m.Kind == MaterialKind.PersonView && m.PersonId == person.Id);
                summary.Text = ArtText($"定妆 · 补充角度 {angles} 张", $"Portrait · {angles} extra views");
            }
            else summary.Text = MaterialLabel(item.Kind) + " · " + (active.Any(m => m.Id == item.Id)
                ? ArtText("本稿已选","Selected") : ArtText("试用后加入本稿","Added when you try it"));
            if (person != null && related.Length == 0)
                summary.Text = ArtText("用「从图片中选」补充角度或衣服。","Import another view or outfit.");
            foreach (var (m,check) in options) check.IsChecked = working.Any(x => x.Id == m.Id);
            description.IsEnabled = working.Any(m => m.Id == item.Id);
        }
        if (related.Length > 0)
        {
            var choices = new StackPanel { Spacing = 6 };
            foreach (var m in related.OrderBy(x => x.Kind))
            {
                var preview = new Image { Source = portraits[m.Id], Width = 60, Height = 60, Stretch = Stretch.Uniform };
                var label = MaterialLabel(m.Kind) + " · " + UniqueMaterialName(m,available);
                var note = ArtNote(label);
                note.IsTextSelectionEnabled = false;
                note.MaxWidth = 230;
                var check = ChatCheck("ArtTry"+options.Count,new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8,
                    Children = {preview,note} },false,true);
                AutomationProperties.SetName(check,label);
                options.Add((m,check));
                check.Click += (_,_) =>
                {
                    working = check.IsChecked == true ? ImagePlan.AddTo(working,[m]) :
                        working.Where(x => x.Id != m.Id).ToArray();
                    if (replace.IsChecked != true) Refresh();
                    else summary.Text = ArtText("当前改用文字造型","Text outfit selected");
                };
                choices.Children.Add(check);
            }
            body.Children.Add(choices);
        }
        if (person != null && item.Kind is MaterialKind.Person or MaterialKind.Outfit)
        {
            body.Children.Add(replace);
            body.Children.Add(replacement);
            void ReplaceLook()
            {
                bool enabled = replace.IsChecked == true;
                replacement.Visibility = enabled ? Visibility.Visible : Visibility.Collapsed;
                foreach (var (m,check) in options.Where(x => x.Item.Kind == MaterialKind.Outfit))
                {
                    check.IsEnabled = !enabled;
                    check.IsChecked = !enabled && working.Any(x => x.Id == m.Id);
                }
                if (item.Kind == MaterialKind.Outfit) description.Visibility = enabled ? Visibility.Collapsed : Visibility.Visible;
                if (enabled)
                {
                    outfit.Children.Clear();
                    outfit.Children.Add(ArtNote(ArtText("改用下方文字。只参考定妆，旧造型不再单独发送。",
                        "Using text below. The portrait stays. The old outfit will no longer be sent separately.")));
                    if (ChoiceKey(scope) == "save") scope.SelectedIndex = 0;
                }
                else Refresh();
            }
            replace.Checked += (_,_) => ReplaceLook();
            replace.Unchecked += (_,_) => ReplaceLook();
        }
        body.Children.Add(description);
        body.Children.Add(scope);
        body.Children.Add(copyName);
        var reset = ArtCommand("ArtTryReset",ArtText("恢复打开时的选择","Reset choices"),() =>
        {
            working = active.Contains(original) ? active : ImagePlan.AddTo(active,[original]);
            if (person != null && !working.Any(m => m.Id == person.Id)) working = ImagePlan.AddTo(working,[person]);
            replace.IsChecked = false;
            replacement.Text = "";
            description.Text = original.Description ?? "";
            scope.SelectedIndex = carry ? 1 : 0;
            Refresh();
        });
        body.Children.Add(reset);
        Refresh();
        var dialog = ArtDialog("Fitting",title,body,ArtText("试用这组素材","Try this selection"));
        dialog.PrimaryButtonClick += (_,e) =>
        {
            if (replace.IsChecked == true && (string.IsNullOrWhiteSpace(replacement.Text) || ChoiceKey(scope) == "save"))
            {
                summary.Text = ArtText("请写下新造型，选择「只改这张」或「这张和后续新稿」。","Enter the outfit and choose this picture or future drafts.");
                e.Cancel = true;
                return;
            }
            if (ChoiceKey(scope) != "save" || !string.IsNullOrWhiteSpace(copyName.Text) && description.IsEnabled) return;
            summary.Text = ArtText("请选中要另存的素材并填写新名称。","Choose this material and name its copy.");
            e.Cancel = true;
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || !OwnsImage(task)) return null;
        var noteText = description.Text.Trim();
        var edited = original with { Description = noteText.Length == 0 && !original.TextOnly ? null : noteText };
        ImageMaterial? saved = null;
        if (ChoiceKey(scope) == "save")
        {
            saved = edited with { Id = Guid.NewGuid().ToString("N"), Name = copyName.Text.Trim() };
            if (edited.Kind != MaterialKind.Person) edited = saved;
        }
        var selection = working.Select(m => m.Id == item.Id ? edited : m).ToArray();
        if (replace.IsChecked == true && person != null)
        {
            var outfitText = new ImageMaterial(Guid.NewGuid().ToString("N"),replacement.Text.Trim(),MaterialKind.Outfit,"",person.Id,"");
            selection = ImagePlan.AddTo(selection,[outfitText]);
        }
        return new(selection,ChoiceKey(scope) == "next",saved);
    }
}
