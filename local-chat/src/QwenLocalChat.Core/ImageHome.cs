namespace QwenLocalChat.Core;

public enum ImageHomeContinuation { Next, View, World, Scene }

public static class ImageHome
{
    // Only hint text uses these fragments. They cannot change bindings, the
    // submitted prompt, or the original title. Omit uncertain instructions.
    private static string[] Subjects(string prompt, IEnumerable<ImageMaterial> selection)
    {
        var phrases = prompt.Split(['。','，',',','\r','\n','；',';','.'],StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        string[] removal = ["移除","去掉","收走","撤掉","不要","没有","不再","删掉","remove","without","no "];
        bool Omit(string phrase) => removal.Any(term => phrase.Contains(term,StringComparison.OrdinalIgnoreCase));
        var active = phrases.Where(t => !Omit(t));
        if (phrases.Any(Omit)) return active.ToArray();
        return active.Concat(selection.Where(m => m.Kind is MaterialKind.Object or MaterialKind.Scene).Select(m => m.Name)).ToArray();
    }

    // A short display label never changes session titles or user text.
    public static string Caption(ImageSession source, bool chinese)
    {
        string Say(string zh,string en) => chinese ? zh : en;
        var phrases = Subjects(source.Prompt,source.Plan.Materials);
        bool Has(params string[] terms) => terms.Any(t => phrases.Any(p => p.Contains(t,StringComparison.OrdinalIgnoreCase)));
        if (Has("书房","study room")) return Has("海边","海湾","seaside") ? Say("海边的小书房","Seaside study") : Say("书房","Study");
        if (Has("收音机","radio")) return Has("雪山","mountain") ? Say("雪山里的收音机","Radio in the snow") : Say("收音机","Radio");
        if (Has("电车","tram")) return Has("山谷","林间","valley") ? Say("山谷里的电车","Tram in the valley") : Say("街头电车","Streetcar");
        if (Has("雨衣","raincoat")) return Say("试穿雨衣","Raincoat fitting");
        if (Has("读信","读一封信","读一封旧信","reading a letter")) return Say("相约读信","Reading a letter");
        if (Has("赶往","赶船","奔跑","running") && Has("渡船","渔港","ferry")) return Say("渔港赶船","Catching the ferry");
        if (Has("渡船","ferry")) return Say("渡口一刻","At the pier");
        if (Has("商品","产品摄影","product shot")) return Say("商品近景","Product study");
        var phrase = phrases
            .Where(s => s.Length is >= 2 and <= 16 && !s.StartsWith("以参考") && !s.StartsWith("请") && !s.StartsWith("保持"))
            .OrderByDescending(s => s.Contains('的') || s.Contains("一辆") || s.Contains("一座"))
            .FirstOrDefault();
        if (phrase != null) return phrase;
        return Say($"画作 · {source.UpdatedAt.LocalDateTime:MM/dd HH:mm}",$"Image · {source.UpdatedAt.LocalDateTime:MM/dd HH:mm}");
    }

    // The suggestion is editable prose. Names and descriptions belong to
    // selectable materials only, never pasted into the editor as hidden rules.
    public static string Draft(ImageHomeContinuation action, string title, IEnumerable<ImageMaterial> materials, bool chinese)
    {
        var selected = materials.ToArray();
        var topics = Subjects(title,selected);
        bool Has(params string[] terms) => terms.Any(t => topics.Any(p => p.Contains(t,StringComparison.OrdinalIgnoreCase)));
        string Say(string zh,string en) => chinese ? zh : en;
        bool study = Has("书房","study room");
        bool radio = Has("收音机","radio") && (!study || action == ImageHomeContinuation.View);
        bool environment = selected.Any(m => m.Kind == MaterialKind.Scene);
        bool ferry = Has("渡船","渔港","ferry");
        bool letter = Has("读信","读一封信","读一封旧信","reading a letter");
        bool cast = selected.Any(m => m.Kind == MaterialKind.Person);
        bool product = !cast && (selected.Any(m => m.Kind == MaterialKind.Object) || Has("商品","产品摄影","product shot"));
        return action switch
        {
            ImageHomeContinuation.Scene when ferry => Say("十年后，同一处渡口已停航。栈桥上长出了野草，只留下空荡的候船亭和晨雾。","Ten years after the ferry closed, wild grass grows on the pier. An empty shelter stands in the morning mist."),
            ImageHomeContinuation.Scene when study => Say("夜深了，移除人物和桌上物件。只留下书房的木窗、书架和月光照亮的空桌面。","After midnight, leave only the study, bookshelves and moonlit empty desk. No people or loose objects."),
            ImageHomeContinuation.Scene when environment => Say("只画环境。沿用场景资料，空出前景，保留远近层次，不画人物和随身物件。","Use the selected setting. Leave the foreground empty. No people or personal belongings."),
            ImageHomeContinuation.Scene => Say("一处开阔的空景，前景留白，用斜射的晨光拉开远近层次。画面中没有人物，也没有随身物品。","An empty, open setting. Leave space in front, with angled morning light separating near and far. No figures or belongings."),
            ImageHomeContinuation.View when radio => Say("从收音机旁贴着桌面向窗外看。旋钮近在眼前，窗外的天空映在刻度盘上。","From beside the radio, look across the desk toward the window. The sky is reflected in the tuning dial."),
            ImageHomeContinuation.View when letter => Say("从读信人身后上方同向俯看。两双手各捏一角，只有一张信纸，纸面朝向读信人。","Look down from just behind the readers. Two pairs of hands hold one letter, facing the readers."),
            ImageHomeContinuation.View when ferry => Say("从船上回望渔港。近处的白色栏杆掠过画面，码头上的身影被汽笛惊起的海鸥围住。","Look back at the pier from the deck. A white railing crosses the foreground as gulls rise above the crowd."),
            ImageHomeContinuation.View when cast => Say("让镜头落到脚边，从水洼的倒影看这一幕，远处的灯光穿过雨丝。","Frame the scene in a puddle at foot level. Distant lights shine through rain."),
            ImageHomeContinuation.View when study => Say("从半开的门缝望进书房。门框贴近镜头，远处窗边的细节清晰可见。","Look into the study through a half-open door, the far window in focus."),
            ImageHomeContinuation.View => Say("正上方俯看，长影斜穿画面，让轮廓和材质成为主角。","Look straight down. Long diagonal shadows reveal shape and texture."),
            ImageHomeContinuation.World when radio => Say("把收音机搬进月球观测站，隔着舷窗能看见地球升起，刻度盘微微发亮。","Place the radio inside a lunar observatory. Earth rises outside the porthole as the dial glows."),
            ImageHomeContinuation.World when cast => Say("同一行人登上一座漂浮在云海上的车站，飞船正在靠岸，衣角被风吹起。","The travelers arrive at a station above the clouds. Wind stirs their clothes as an airship docks."),
            ImageHomeContinuation.World when study => Say("把房间移到海底，保留室内布局，让鲸群的影子掠过窗边。","Move the room under the ocean, keep its layout and cast the shadow of passing whales across the window."),
            ImageHomeContinuation.World => Say("把材质换成透明的彩色玻璃，让光线穿过轮廓，在深色背景上留下交叠的色块。","Reimagine the forms as colored glass. Cast overlapping patches of light onto a dark ground."),
            ImageHomeContinuation.Next when ferry && letter => Say("汽笛响了，收信赶船。读信人收起信，奔向快要收起的跳板。","The ferry horn sounds. The readers fold the letter and run toward the rising gangway."),
            ImageHomeContinuation.Next when ferry => Say("船离岸了，水面泛起白浪。镜头贴近船舷，岸边的房子渐渐变小，水里的倒影碎成一片。","White waves as the boat leaves. From the railing, watch the shore recede and reflections break apart."),
            ImageHomeContinuation.Next when study => Say("窗外飘起第一场雪。保留书房的格局。窗沿积了一层薄雪，屋里只亮着桌角的一盏暖灯。","First snow at the window. Keep the study layout. A warm desk lamp glows beside the snow-dusted sill."),
            ImageHomeContinuation.Next when radio => Say("让收音机在橱窗亮起。橱窗内只有一束暖光，刻度盘微亮，雨夜的街灯倒映在玻璃上。","Light the radio in a shop window. The glowing dial is framed by wet street reflections."),
            ImageHomeContinuation.Next when environment => Say("让晚霞落在远处。保留场景的空间关系，把近处压暗，远处留一小块明亮的暖色。","Light the distance at sunset. Preserve the space, with dark foregrounds and a small warm glow beyond."),
            ImageHomeContinuation.Next when product => Say("换一盏橱窗灯。让一束暖光从斜上方打在商品上，转过四分之一圈，让侧面的细节也露出来。","Try a new window light. Turn the product a quarter turn under a single warm spotlight."),
            ImageHomeContinuation.Next when cast => Say("让风吹动衣摆。镜头靠近人物，侧光勾出轮廓，背景虚化。","A breeze lifts the fabric. Move closer and outline the figures with side light against a soft background."),
            ImageHomeContinuation.Next => Say("试试冷暖对调。保留主要形状，把大面积的颜色换成冷调，只留一处暖色作为焦点。","Reverse warm and cool. Keep the main shapes, with a cool palette and a single warm accent."),
            _ => throw new ArgumentOutOfRangeException(nameof(action))
        };
    }

    public static ImagePlan Continue(ImageSession source, ImageHomeContinuation action)
    {
        if (source.State != ImageState.Completed || source.PictureHash == null) throw new InvalidDataException("原图不可用。");
        var materials = source.NextMaterials;
        bool actor = materials.Any(m => m.Kind == MaterialKind.Person);
        var selected = action switch
        {
            ImageHomeContinuation.Scene => materials.Where(m => m.Kind is MaterialKind.Scene or MaterialKind.Layout or MaterialKind.Style).ToArray(),
            ImageHomeContinuation.World => materials.Where(m => m.Kind is MaterialKind.Person or MaterialKind.PersonView or MaterialKind.Outfit
                or MaterialKind.Style or MaterialKind.Object || !actor && m.Kind == MaterialKind.Scene).ToArray(),
            _ => materials
        };
        // For a free-form painting with no reusable subject yet, the original
        // is the only visual source. Keep the canvas explicit and removable.
        // Never reintroduce a discarded subject through the full painting.
        // At four distinct pictures the selected references take precedence.
        bool canvas = action != ImageHomeContinuation.Scene &&
            (action == ImageHomeContinuation.View || !selected.Any(m => !m.TextOnly && m.Kind != MaterialKind.Style) ||
             action == ImageHomeContinuation.Next && !actor) &&
            selected.Where(m => !m.TextOnly).Select(m => m.Sha256).Append(source.PictureHash)
                .Distinct(StringComparer.OrdinalIgnoreCase).Count() <= 4;
        return new() { Materials = selected, Canvas = canvas ? new(source.Id,source.PictureHash) : null };
    }
}
