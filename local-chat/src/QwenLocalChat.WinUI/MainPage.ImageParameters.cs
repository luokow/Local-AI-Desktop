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
    private static string NextImageSettings(ImageSession task) =>
        (task.DraftCount > 1 ? BatchLabel(task.DraftCount) + "  " : "") +
        (task.ApiScopeId == null ? ImageSettingsText(task.DraftSettings) : ImageSizeText(task.DraftSettings));

    private static string ImageSizeText(ImageGenerationSettings s) => $"{s.Width} × {s.Height}";

    private static string ImageAdapterText(ImageGenerationSettings s) => s.Adapter == "none"
        ? UiLanguage.Pick(" · 不使用 Turbo", " · No Turbo")
        : UiLanguage.Pick($" + {s.Steps} 步 Turbo LoRA", $" + {s.Steps}-step Turbo LoRA");

    private static string ImageSettingsText(ImageGenerationSettings s)
    {
        var seed = s.Seed == -1 ? UiLanguage.Pick("随机种子", "Random seed") : UiLanguage.Pick($"种子 {s.Seed}", $"Seed {s.Seed}");
        var steps = UiLanguage.Pick($"{s.Steps} 步", $"{s.Steps} steps");
        if (s.Adapter != "none") steps += " Turbo";
        return $"{ImageSizeText(s)}  {steps}  CFG {s.Cfg:G}  {seed}";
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
        if (action != ImageSettingsAction.Overview)
        {
            await EditImageParametersAsync(action);
            return;
        }
        RefreshImageSettings();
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
    }

    private void ImageProfileButton_Click(object sender, RoutedEventArgs args)
    {
        if (_images?.Active.ApiScopeId != null) OpenWorkspaceApi(WorkspaceKind.Image);
        else OpenSettings(SettingsSectionKind.Image);
    }

    private async void ImageParameters_Click(object sender, RoutedEventArgs e)
        => await EditImageParametersAsync();

    private async Task EditImageParametersAsync(ImageSettingsAction? target = null)
    {
        bool fromSettings = target.HasValue, defaultsOnly = target == ImageSettingsAction.Blank;
        if (_imageParameterDialog || _images == null || (!fromSettings && !ShowingImages)
            || (!defaultsOnly && _images.Active == _runningImage)) return;
        var task = _images.Active;
        bool api = !defaultsOnly && task.ApiScopeId != null;
        string? notice = null;
        var resources = Application.Current.Resources;
        Button Command(string id, string caption, Action onClick)
        {
            var button = Identify(new Button
            {
                Content = caption, Style = (Style)resources["ToolbarButtonStyle"], Padding = new Thickness(10, 5, 10, 5)
            }, id);
            button.Click += (_, _) => onClick();
            return button;
        }
        static Grid Pair(FrameworkElement first, FrameworkElement second)
        {
            var grid = new Grid { ColumnSpacing = 12 };
            grid.ColumnDefinitions.Add(new ColumnDefinition());
            grid.ColumnDefinitions.Add(new ColumnDefinition());
            Grid.SetColumn(second, 1);
            grid.Children.Add(first);
            grid.Children.Add(second);
            return grid;
        }
        var width = ImageField("ImageWidth", UiLanguage.Pick("宽度 (px)", "Width (px)"));
        var height = ImageField("ImageHeight", UiLanguage.Pick("高度 (px)", "Height (px)"));
        var format = ImageChoice(UiLanguage.Pick("常用画幅", "Canvas"), "ImageAspectPreset",
            ImageFormats.Select(f => (f.Ratio, $"{f.Ratio}   {f.Width} × {f.Height}"))
                .Prepend(("", UiLanguage.Pick("自定义", "Custom"))), "");
        var count = ImageChoice(UiLanguage.Pick("本次张数", "This run"), "ImageBatchCount",
            Enumerable.Range(1, ImageWorkspace.MaximumBatchSize).Select(n => (n.ToString(), BatchLabel(n))),
            (defaultsOnly ? 1 : task.DraftCount).ToString());
        var recipe = ImageChoice(UiLanguage.Pick("采样方案", "Preset"), "ImageSamplingPreset",
            [("", UiLanguage.Pick("自定义", "Custom")), ("4", UiLanguage.Pick("4 步 Turbo", "4-step Turbo")),
             ("8", UiLanguage.Pick("8 步 Turbo", "8-step Turbo")),
             ("35", UiLanguage.Pick("常规 · 35 步", "35 steps"))], "");
        var steps = ImageField("ImageSteps", UiLanguage.Pick("采样步数", "Steps"));
        var cfg = ImageField("ImageCfg", "CFG");
        var seed = ImageField("ImageSeed", UiLanguage.Pick("种子", "Seed"));
        var random = Identify(new CheckBox
        {
            Style = (Style)resources["StableCheckBoxStyle"], IsChecked = true,
            Content = UiLanguage.Pick("每次随机", "Randomize"), VerticalAlignment = VerticalAlignment.Bottom
        }, "ImageRandom");
        var shape = Identify(new Border
        {
            BorderBrush = (Brush)resources["AccentBrush"], BorderThickness = new Thickness(2),
            Background = (Brush)resources["InputMaterial"], CornerRadius = new CornerRadius(4),
            HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center
        }, "ImageAspect");
        var frame = new Grid { Width = 60, Height = 54, Children = { shape } };
        var hint = Identify(new TextBlock
        {
            TextWrapping = TextWrapping.Wrap, Style = (Style)resources["DialogBodyTextStyle"]
        }, "ImageParameterHint");
        AutomationProperties.SetLiveSetting(hint, Microsoft.UI.Xaml.Automation.Peers.AutomationLiveSetting.Polite);
        var batchHint = Identify(new TextBlock
        {
            TextWrapping = TextWrapping.Wrap, Style = (Style)resources["DialogBodyTextStyle"]
        }, "ImageBatchHint");
        var panel = new StackPanel { Spacing = 10 };
        var remember = Identify(new CheckBox
        {
            Style = (Style)resources["StableCheckBoxStyle"],
            Content = UiLanguage.Pick("新建时沿用参数（张数除外）", "Use for new drafts (except image count)"),
            IsChecked = !defaultsOnly && !task.LocalSettings && task.DraftSettings == _images.Preferences
        }, "ImageRememberSettings");
        ReadingTypography.SetInterfaceSize(random, 14);
        ReadingTypography.SetInterfaceSize(remember, 13);
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme,
            Title = defaultsOnly ? UiLanguage.Pick("新建空白稿的默认参数", "Defaults for new blank drafts")
                : fromSettings ? UiLanguage.Pick("当前稿的下一次生成", "Next run for this draft")
                : UiLanguage.Pick("生图参数", "Image parameters"),
            Tag = new FloatingPanel.Purpose("image-parameters"),
            Content = new ScrollViewer
            {
                Content = panel, VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                HorizontalScrollMode = ScrollMode.Disabled,
                MaxHeight = Math.Clamp(ActualHeight - 240, 156, 520)
            },
            PrimaryButtonText = UiLanguage.Pick("应用", "Apply"),
            CloseButtonText = UiLanguage.Pick("取消", "Cancel"),
            DefaultButton = ContentDialogButton.Primary
        };
        var dimensions = new Grid { ColumnSpacing = 12 };
        dimensions.ColumnDefinitions.Add(new ColumnDefinition());
        dimensions.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        dimensions.Children.Add(Pair(width, height));
        Grid.SetColumn(frame, 1);
        dimensions.Children.Add(frame);
        var swap = Command("ImageSwapDimensions", UiLanguage.Pick("交换宽高", "Swap sides"), () =>
        {
            (width.Text, height.Text) = (height.Text, width.Text);
        });
        swap.VerticalAlignment = VerticalAlignment.Bottom;
        panel.Children.Add(Pair(format, swap));
        panel.Children.Add(dimensions);
        if (api)
        {
            panel.Children.Add(count);
            remember.IsChecked = false;
            remember.Visibility = Visibility.Collapsed;
        }
        else
        {
            panel.Children.Add(defaultsOnly ? recipe : Pair(recipe, count));
            panel.Children.Add(Pair(steps, cfg));
            panel.Children.Add(Pair(seed, random));
        }
        panel.Children.Add(hint);
        if (!defaultsOnly)
        {
            panel.Children.Add(batchHint);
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
            pending = s.IsValid && (!seed.IsEnabled || validSeed) ? s : null;
            dialog.IsPrimaryButtonEnabled = pending != null;
            bool validSize = (s with { Steps = 4, Cfg = 1, Seed = -1 }).IsValid;
            shape.Visibility = validSize ? Visibility.Visible : Visibility.Collapsed;
            if (validSize)
            {
                double scale = 50d / Math.Max(w, h);
                shape.Width = w * scale;
                shape.Height = h * scale;
                AutomationProperties.SetName(shape, ImageSizeText(s));
            }
            hint.Text = !validSize ? UiLanguage.Pick("宽高须为 256–2048 之间的 16 的倍数，总像素不超过 1,572,864。",
                    "Use multiples of 16 from 256 to 2048, up to 1,572,864 pixels.")
                : n is < 1 or > 50 ? UiLanguage.Pick("请输入 1–50 的整数步数。", "Enter 1–50 whole steps.")
                : !s.IsValid ? UiLanguage.Pick("CFG 请填 1–20 的数字，可用小数。", "Enter a CFG value from 1 to 20.")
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
        actions.Children.Add(Command("ImageResetDefaults", UiLanguage.Pick("恢复默认", "Reset"), () =>
        {
            count.SelectedIndex = 0;
            Fill(api ? task.DraftSettings with { Width = 1024, Height = 1024 } : new());
        }));
        if (!defaultsOnly && !api && task.Result is { Seed: >= 0 } result)
            actions.Children.Add(Command("ImageReuseSeed", UiLanguage.Pick("使用原图种子", "Use original seed"), () =>
            {
                seed.Text = result.Seed.ToString();
                random.IsChecked = false;
                Update();
            }));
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
        Fill(defaultsOnly ? _images.Preferences : task.DraftSettings);
        _imageParameterDialog = true;
        try
        {
            if (await dialog.ShowAsync() != ContentDialogResult.Primary || pending == null ||
                _disposed || (fromSettings ? !SettingsPanel.ShowingImageSettings : !ShowingImages)
                || (!defaultsOnly && (_images.Active != task || task == _runningImage))) return;
            var prior = (task.DraftSettings, _images.Preferences, task.DraftCount, task.LocalSettings);
            if (defaultsOnly) _images.ApplyNewDraftDefaults(pending);
            else _images.ApplyParameters(pending, count.SelectedIndex + 1, remember.IsChecked == true);
            if (!SaveImages(fromSettings))
            {
                (task.DraftSettings, _images.Preferences, task.DraftCount, task.LocalSettings) = prior;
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
