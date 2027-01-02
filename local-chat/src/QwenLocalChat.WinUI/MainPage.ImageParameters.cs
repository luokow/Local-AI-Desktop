using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private bool _imageParameterDialog;

    private static readonly (string Ratio, int Width, int Height)[] ImageFormats =
    [
        ("1:1", 1024,1024), ("4:3", 1024,768), ("3:4", 768,1024),
        ("16:9", 1280,720), ("9:16", 720,1280), ("3:2", 1152,768), ("2:3", 768,1152),
        ("5:4", 1120,896), ("4:5", 896,1120), ("21:9", 1344,576)
    ];

    private static string BatchLabel(int count) => UiLanguage.Pick($"{count} 张", $"{count} image" + (count == 1 ? "" : "s"));
    private static ComboBox ImageChoice(string header, string id, IEnumerable<(string Key,string Label)> options, string initial)
    {
        var choice = ChatChoice(header, id, options, initial);
        choice.MinWidth = 0;
        AutomationProperties.SetName(choice, header);
        ReadingTypography.SetInterfaceSize(choice, 14);
        foreach (var item in choice.Items.OfType<ComboBoxItem>())
        {
            ReadingTypography.SetInterfaceSize(item, 14);
            AutomationProperties.SetName(item, (string)item.Content);
            ToolTipService.SetToolTip(item, item.Content);
        }
        return choice;
    }

    private static TextBox ImageField(string id, string label)
    {
        var resources = Application.Current.Resources;
        var box = Identify(new TextBox
        {
            Header = label, Style = (Style)resources["CompactSettingsTextBoxStyle"],
            HorizontalAlignment = HorizontalAlignment.Stretch, MinWidth = 0, MaxWidth = double.PositiveInfinity,
            Background = (Brush)resources["WorkspacePanelBrush"],
            BorderBrush = (Brush)resources["StrongBorderBrush"], BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6)
        }, id);
        AutomationProperties.SetName(box, label);
        return box;
    }
    private static string NextImageSettings(ImageSession task, bool compact = false) =>
        (task.DraftCount > 1 ? BatchLabel(task.DraftCount) + "  " : "") +
        (task.ApiScopeId == null ? ImageSettingsText(task.DraftSettings, compact) : ImageSizeText(task.DraftSettings));

    private static string ImageSizeText(ImageGenerationSettings s) => $"{s.Width} × {s.Height}";

    private static string ImageAdapterText(ImageGenerationSettings s) => s.Adapter == "none"
        ? UiLanguage.Pick(" · 不使用 Turbo", " · No Turbo")
        : UiLanguage.Pick($" + {s.Steps} 步 Turbo LoRA", $" + {s.Steps}-step Turbo LoRA");

    private static string ImageSettingsText(ImageGenerationSettings s, bool compact = false)
    {
        var seed = s.Seed == -1 ? UiLanguage.Pick("随机种子", "Random\u00a0seed") : UiLanguage.Pick($"种子 {s.Seed}", $"Seed {s.Seed}");
        var steps = UiLanguage.Pick($"{s.Steps} 步", $"{s.Steps} steps");
        if (s.Adapter != "none") steps += " Turbo";
        var separator = compact ? "\n" : "  ";
        return $"{ImageSizeText(s)}  {steps}{separator}CFG {s.Cfg:G}  {seed}";
    }

    internal const string ImageModelName = ImageGenerationClient.ModelName;
    private const string ImageBaseModel = "ChatR Omni v0.2 Q4_K_M";
    private static string ImageModelDetails(ImageGenerationSettings settings)
        => ImageBaseModel + ImageAdapterText(settings);

    private async void ShowImageSettings(ImageSettingsAction action)
    {
        if (_disposed || _imageParameterDialog) return;
        if (!LoadImages(out var error))
        {
            SettingsPanel.SetImageSummary("", "", "", "", false,
                error ?? UiLanguage.Pick("无法读取生图参数。", "Image settings unavailable."));
            return;
        }
        if (action == ImageSettingsAction.Current) await EditImageParametersAsync(fromSettings: true);
        else if (action == ImageSettingsAction.SaveDefaults) SaveImageDefaults();
        else RefreshImageSettings();
    }

    private void RefreshImageSettings(string? notice = null)
    {
        // The selected section prepares its content before the settings pane
        // becomes hit-testable, including when opening it from another workspace.
        if (_images == null || _disposed) return;
        var task = _images.Active;
        var title = HasImageWork(task)
            ? ImageChoices(_images.Sessions.Where(t => t == task || HasImageWork(t))).First(i => i.Id == task.Id).Title
            : UiLanguage.Pick("空白草稿", "Blank draft");
        if (task == _runningImage)
            notice ??= UiLanguage.Pick("正在生成，结束后可修改本稿参数。", "You can edit this draft after generation finishes.");
        SettingsPanel.SetImageSummary(title,
            task.ApiScopeId == null ? BatchLabel(task.DraftCount) + "  " + ImageSettingsText(task.DraftSettings) : NextImageSettings(task),
            ImageSettingsText(_images.Preferences), ImageBaseModel, task != _runningImage, notice,
            task.ApiScopeId is { } scope ? WorkspaceApiLabel(WorkspaceKind.Image, scope) : null);
        if (!SettingsPanel.HasImageDefaultsEditor || _defaultsBaseline != _images.Preferences && !SettingsPanel.ImageDefaultsDirty)
        {
            _defaultsBaseline = _images.Preferences;
            var editor = BuildImageParameters(task, _defaultsBaseline, defaultsOnly: true, allowRemember: false,
                values =>
                {
                    _pendingDefaults = values;
                    SettingsPanel.ImageDefaultsChanged(values != _defaultsBaseline, values != null);
                });
            SettingsPanel.SetImageDefaultsEditor(editor.Body);
        }
    }

    private ImageGenerationSettings? _defaultsBaseline;
    private ImageGenerationSettings? _pendingDefaults;

    private void SaveImageDefaults()
    {
        if (_images == null || !SettingsPanel.ShowingImageSettings || !SettingsPanel.ImageDefaultsDirty
            || _pendingDefaults is not { IsValid: true } pending) return;
        var original = _images.Preferences;
        if (_defaultsBaseline != original)
        {
            RefreshImageSettings(UiLanguage.Pick("新稿默认值已更新。请重新打开设置后再编辑。",
                "New draft defaults changed. Reopen settings to edit the latest values."));
            return;
        }
        _images.ApplyNewDraftDefaults(pending);
        if (!SaveImages(allowUnopened: true))
        {
            _images.Preferences = original;
            RefreshImageSettings(UiLanguage.Pick("保存失败，原参数未变。", "Save failed. Previous values retained."));
            return;
        }
        SettingsPanel.ImageDefaultsChanged(false, true);
        RefreshImageSettings(UiLanguage.Pick("已保存新稿默认值。本稿保留原参数。", "Defaults saved. This draft is unchanged."));
        if (ShowingImages) UpdateImageAction();
    }

    private sealed record ImageParameterForm(StackPanel Body, ComboBox Count, CheckBox Remember, ComboBox Quality);

    private static Grid InlineSettingPair(FrameworkElement left, FrameworkElement right)
    {
        var grid = ParameterPair(left, right);
        grid.ColumnSpacing = 20;
        grid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        grid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        grid.SizeChanged += (_, args) =>
        {
            var wide = args.NewSize.Width >= (UiLanguage.IsEnglish ? 820 : 720);
            grid.RowSpacing = wide ? 0 : 10;
            Grid.SetColumnSpan(left, wide ? 1 : 2);
            Grid.SetColumnSpan(right, wide ? 1 : 2);
            Grid.SetColumn(right, wide ? 1 : 0);
            Grid.SetRow(right, wide ? 0 : 1);
        };
        return grid;
    }

    private static ImageParameterForm BuildImageParameters(ImageSession task, ImageGenerationSettings initial,
        bool defaultsOnly, bool allowRemember, Action<ImageGenerationSettings?> changed)
    {
        bool api = !defaultsOnly && task.ApiScopeId != null;
        var prefix = defaultsOnly ? "Blank" : "";
        var resources = Application.Current.Resources;
        var width = ImageField(prefix + "ImageWidth", UiLanguage.Pick("宽度 (px)", "Width (px)"));
        var height = ImageField(prefix + "ImageHeight", UiLanguage.Pick("高度 (px)", "Height (px)"));
        var format = ImageChoice(UiLanguage.Pick("常用画幅", "Canvas"), prefix + "ImageAspectPreset",
            ImageFormats.Select(f => (f.Ratio, $"{f.Ratio}   {f.Width} × {f.Height}"))
                .Prepend(("", UiLanguage.Pick("自定义", "Custom"))), "");
        var count = ImageChoice(UiLanguage.Pick("本次张数", "This run"), prefix + "ImageBatchCount",
            Enumerable.Range(1, ImageWorkspace.MaximumBatchSize).Select(n => (n.ToString(), BatchLabel(n))),
            (defaultsOnly ? 1 : task.DraftCount).ToString());
        var quality = ImageChoice(UiLanguage.Pick("云端质量", "Cloud quality"), prefix + "ImageApiQuality",
            [("", UiLanguage.Pick("服务默认", "Provider default")), ("low", UiLanguage.Pick("草图  低", "Draft  low")),
             ("medium", UiLanguage.Pick("中", "Medium")), ("high", UiLanguage.Pick("成品  高", "Final  high")),
             ("xhigh", UiLanguage.Pick("极高（需服务支持）", "Extra high (if supported)")),
             ("max", UiLanguage.Pick("最高（需服务支持）", "Maximum (if supported)"))],
            task.DraftApiQuality ?? "");
        var recipe = ImageChoice(UiLanguage.Pick("采样方案", "Preset"), prefix + "ImageSamplingPreset",
            [("", UiLanguage.Pick("自定义", "Custom")), ("4", UiLanguage.Pick("4 步 Turbo", "4-step Turbo")),
             ("8", UiLanguage.Pick("8 步 Turbo", "8-step Turbo")),
             ("35", UiLanguage.Pick("常规 · 35 步", "35 steps"))], "");
        var steps = ImageField(prefix + "ImageSteps", UiLanguage.Pick("采样步数", "Steps"));
        var cfg = ImageField(prefix + "ImageCfg", "CFG");
        var seed = ImageField(prefix + "ImageSeed", UiLanguage.Pick("种子", "Seed"));
        var random = Identify(new CheckBox
        {
            Style = (Style)resources["StableCheckBoxStyle"], IsChecked = true,
            Content = UiLanguage.Pick("每次随机", "Randomize"), VerticalAlignment = VerticalAlignment.Bottom
        }, prefix + "ImageRandom");
        var shape = Identify(new Border
        {
            BorderBrush = (Brush)resources["AccentBrush"], BorderThickness = new Thickness(2),
            Background = (Brush)resources["InputMaterial"], CornerRadius = new CornerRadius(4),
            HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center
        }, prefix + "ImageAspect");
        var frame = new Grid { Width = 60, Height = 54, Children = { shape } };
        var hint = Identify(new TextBlock
        {
            TextWrapping = TextWrapping.Wrap, Style = (Style)resources["DialogBodyTextStyle"]
        }, prefix + "ImageParameterHint");
        AutomationProperties.SetLiveSetting(hint, Microsoft.UI.Xaml.Automation.Peers.AutomationLiveSetting.Polite);
        var batchHint = Identify(new TextBlock
        {
            TextWrapping = TextWrapping.Wrap, Style = (Style)resources["DialogBodyTextStyle"]
        }, prefix + "ImageBatchHint");
        var panel = new StackPanel { Spacing = 10 };
        var remember = Identify(new CheckBox
        {
            Style = (Style)resources["StableCheckBoxStyle"],
            Content = UiLanguage.Pick("新建时沿用参数（张数除外）", "Use for new drafts (except image count)"),
            IsChecked = false, IsEnabled = allowRemember
        }, prefix + "ImageRememberSettings");
        ReadingTypography.SetInterfaceSize(random, 14);
        ReadingTypography.SetInterfaceSize(remember, 13);
        var dimensions = new Grid { ColumnSpacing = 12 };
        dimensions.ColumnDefinitions.Add(new ColumnDefinition());
        dimensions.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        dimensions.Children.Add(ParameterPair(width, height));
        Grid.SetColumn(frame, 1);
        dimensions.Children.Add(frame);
        var swap = ParameterCommand(prefix + "ImageSwapDimensions", UiLanguage.Pick("交换宽高", "Swap sides"), () =>
        {
            (width.Text, height.Text) = (height.Text, width.Text);
        });
        swap.VerticalAlignment = VerticalAlignment.Bottom;
        var canvas = ParameterPair(format, swap);
        if (defaultsOnly)
        {
            // Reflow the same inputs. A resize must keep the draft, validation and focus.
            var framing = new StackPanel { Spacing = 10, Children = { canvas, dimensions } };
            var sampling = new StackPanel { Spacing = 10, Children = { recipe, ParameterPair(steps, cfg) } };
            panel.Children.Add(InlineSettingPair(framing, sampling));
            panel.Children.Add(InlineSettingPair(ParameterPair(seed, random), hint));
        }
        else
        {
            panel.Children.Add(canvas);
            panel.Children.Add(dimensions);
            if (api)
            {
                panel.Children.Add(count);
                panel.Children.Add(quality);
                remember.Visibility = Visibility.Collapsed;
            }
            else
            {
                panel.Children.Add(ParameterPair(recipe, count));
                panel.Children.Add(ParameterPair(steps, cfg));
                panel.Children.Add(ParameterPair(seed, random));
            }
            panel.Children.Add(hint);
            panel.Children.Add(batchHint);
            if (!allowRemember && !api)
                remember.Content = UiLanguage.Pick("请先保存或撤销新稿默认值，才能同步参数。",
                    "Save or undo the new draft defaults before copying these values.");
            panel.Children.Add(remember);
        }
        ImageGenerationSettings? pending = null;
        bool updating = false;

        void Update()
        {
            if (updating) return;
            seed.IsEnabled = random.IsChecked != true;
            int.TryParse(width.Text, out int w);
            int.TryParse(height.Text, out int h);
            int.TryParse(steps.Text, out int n);
            double.TryParse(cfg.Text, NumberStyles.AllowDecimalPoint | NumberStyles.AllowLeadingWhite | NumberStyles.AllowTrailingWhite,
                CultureInfo.InvariantCulture, out double guidance);
            bool validSeed = int.TryParse(seed.Text, out int number) && number >= 0;
            var s = new ImageGenerationSettings(w, h, n, guidance, seed.IsEnabled ? number : -1);
            updating = true;
            format.SelectedIndex = 1 + Array.FindIndex(ImageFormats, f => f.Width == w && f.Height == h);
            recipe.SelectedIndex = (n, guidance) switch { (4, 1) => 1, (8, 1) => 2, (35, 5) => 3, _ => 0 };
            updating = false;
            batchHint.Visibility = count.SelectedIndex > 0 ? Visibility.Visible : Visibility.Collapsed;
            batchHint.Text = UiLanguage.Pick("只对本次生效，逐张生成。", "This run only. Images are generated one at a time. ")
                + (api ? UiLanguage.Pick("每张单独请求，可能逐张收费。","Each request may be billed. ") :
                    seed.IsEnabled ? UiLanguage.Pick("种子逐张加 1，到上限后从 0 开始。","Seeds increase by 1 and wrap to 0.") :
                    UiLanguage.Pick("每张单独取随机种子。","Each image gets a random seed."))
                + UiLanguage.Pick("取消或失败后停止，已完成的图片保留。"," Cancelling or a failure stops the run and keeps completed images.");
            pending = (api ? s.IsApiValid : s.IsValid) && (!seed.IsEnabled || validSeed) ? s : null;
            changed(pending);
            var sizeOnly = s with { Steps = 4, Cfg = 1, Seed = -1 };
            bool validSize = api ? sizeOnly.IsApiValid : sizeOnly.IsValid;
            shape.Visibility = validSize ? Visibility.Visible : Visibility.Collapsed;
            if (validSize)
            {
                double scale = 50d / Math.Max(w, h);
                shape.Width = w * scale;
                shape.Height = h * scale;
                AutomationProperties.SetName(shape, ImageSizeText(s));
            }
            hint.Text = !validSize ? (api ? UiLanguage.Pick("宽高须为 256–3840 的 16 的倍数，总像素不超过 8,294,400；服务可能另有限制。",
                    "Use multiples of 16 from 256 to 3840, up to 8,294,400 pixels; the service may have other limits.") :
                UiLanguage.Pick("宽高须为 256–2048 之间的 16 的倍数，总像素不超过 1,572,864。",
                    "Use multiples of 16 from 256 to 2048, up to 1,572,864 pixels."))
                : n is < 1 or > 50 ? UiLanguage.Pick("请输入 1–50 的整数步数。", "Enter 1–50 whole steps.")
                : !(api ? s.IsApiValid : s.IsValid) ? UiLanguage.Pick("CFG 请填 1–20 的数字，可用小数。", "Enter a CFG value from 1 to 20.")
                : pending == null ? UiLanguage.Pick("固定种子请填 0–2147483647 的整数。", "Use a whole seed from 0 to 2147483647.")
                : api ? UiLanguage.Pick("请使用服务商支持的尺寸。本机步数、CFG 和种子不会发送。", "Choose a supported size. Local steps, CFG and seed are not sent.")
                : s.Adapter == "none" ? UiLanguage.Pick("仅用 ChatR 主模型，建议 35 步、CFG 5。4 或 8 步会自动启用 Turbo。",
                    "ChatR without Turbo. Try 35 steps and CFG 5. Use 4 or 8 steps for Turbo.")
                : UiLanguage.Pick("4 或 8 步自动启用 Turbo LoRA，建议 CFG 1。", "4 or 8 steps use Turbo LoRA. Recommended CFG 1.");
        }

        void Fill(ImageGenerationSettings values)
        {
            updating = true;
            width.Text = values.Width.ToString();
            height.Text = values.Height.ToString();
            steps.Text = values.Steps.ToString();
            cfg.Text = values.Cfg.ToString("G", CultureInfo.InvariantCulture);
            random.IsChecked = values.Seed == -1;
            seed.Text = (values.Seed == -1 ? (defaultsOnly ? 0 : Math.Max(0, task.Result?.Seed ?? 0)) : values.Seed).ToString();
            updating = false;
            Update();
        }
        var actions = new ChipWrapPanel { HorizontalSpacing = 8, VerticalSpacing = 6 };
        actions.Children.Add(ParameterCommand(prefix + "ImageResetDefaults", UiLanguage.Pick("恢复默认", "Reset"), () =>
        {
            count.SelectedIndex = 0;
            Fill(api ? task.DraftSettings with { Width = 1024, Height = 1024 } : new());
        }));
        if (!defaultsOnly && !api && task.Result is { Seed: >= 0 } result)
            actions.Children.Add(ParameterCommand(prefix + "ImageReuseSeed", UiLanguage.Pick("使用原图种子", "Use original seed"), () =>
            {
                seed.Text = result.Seed.ToString();
                random.IsChecked = false;
                Update();
            }));
        if (defaultsOnly)
            actions.Children.Add(ParameterCommand("BlankImageUndo", UiLanguage.Pick("撤销更改", "Undo changes"), () => Fill(initial)));
        panel.Children.Add(actions);
        format.SelectionChanged += (_, _) =>
        {
            if (updating || format.SelectedIndex <= 0) return;
            var f = ImageFormats[format.SelectedIndex - 1];
            updating = true;
            width.Text = f.Width.ToString();
            height.Text = f.Height.ToString();
            updating = false;
            Update();
        };
        recipe.SelectionChanged += (_, _) =>
        {
            if (updating || recipe.SelectedIndex <= 0) return;
            updating = true;
            steps.Text = ChoiceKey(recipe);
            cfg.Text = steps.Text == "35" ? "5" : "1";
            updating = false;
            Update();
        };
        count.SelectionChanged += (_, _) => Update();
        foreach (var field in new[] { width, height, steps, cfg, seed }) field.TextChanged += (_, _) => Update();
        random.Checked += (_, _) => Update();
        random.Unchecked += (_, _) => Update();
        Fill(initial);
        return new(panel, count, remember, quality);
    }

    private async void ImageParameters_Click(object sender, RoutedEventArgs e)
        => await EditImageParametersAsync();

    private async Task EditImageParametersAsync(bool fromSettings = false)
    {
        if (_imageParameterDialog || _images == null || (!fromSettings && !ShowingImages)
            || _images.Active == _runningImage) return;
        var task = _images.Active;
        var scope = task.ApiScopeId;
        var initial = task.DraftSettings;
        var initialQuality = task.DraftApiQuality;
        string? notice = null;
        ImageGenerationSettings? pending = null;
        ContentDialog? owner = null;
        var editor = BuildImageParameters(task, initial, defaultsOnly: false,
            allowRemember: !fromSettings || !SettingsPanel.ImageDefaultsDirty, values =>
            {
                pending = values;
                if (owner != null) owner.IsPrimaryButtonEnabled = values != null;
            });
        var dialog = ParameterDialog(fromSettings ? UiLanguage.Pick("当前稿的下一次生成", "Next run for this draft")
            : UiLanguage.Pick("生图参数", "Image parameters"), "image-parameters", editor.Body);
        owner = dialog;
        dialog.IsPrimaryButtonEnabled = pending != null;
try
        {
            if (await dialog.ShowAsync() != ContentDialogResult.Primary || pending == null ||
                _disposed || (fromSettings ? !SettingsPanel.ShowingImageSettings : !ShowingImages)
                || _images.Active != task || task == _runningImage || task.ApiScopeId != scope || task.DraftSettings != initial || task.DraftApiQuality != initialQuality) return;
            var prior = (task.DraftSettings, _images.Preferences, task.DraftCount, task.LocalSettings, task.DraftApiQuality);
            _images.ApplyParameters(pending, editor.Count.SelectedIndex + 1, editor.Remember.IsChecked == true);
            if (scope != null) task.DraftApiQuality = ChoiceKey(editor.Quality) is { Length: > 0 } selectedQuality ? selectedQuality : null;
            if (!SaveImages(fromSettings))
            {
                (task.DraftSettings, _images.Preferences, task.DraftCount, task.LocalSettings, task.DraftApiQuality) = prior;
                notice = UiLanguage.Pick("保存失败，原参数未变。", "Save failed. Previous values retained.");
                return;
            }
            if (ShowingImages)
            {
                UpdateImageAction();
                RefreshImageChoices();
                RefreshRailHistory();
                UpdateStudioRecents();
            }
        }
        catch (Exception error)
        {
            var message = UiLanguage.Pick("无法打开生图参数。", "Could not open image parameters. ") + error.Message;
            if (fromSettings) notice = message;
            else SetImageStatus(message);
        }
        finally
        {
            _imageParameterDialog = false;
            if (fromSettings && SettingsPanel.ShowingImageSettings) RefreshImageSettings(notice);
        }
    }
}
