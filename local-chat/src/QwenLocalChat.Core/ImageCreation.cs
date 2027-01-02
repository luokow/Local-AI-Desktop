using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

[JsonConverter(typeof(JsonStringEnumConverter<MaterialKind>))]
public enum MaterialKind { Person, Outfit, Scene, Object, Style, Layout, PersonView }

// A reference is an immutable view of one asset. Different roles may share the same PNG.
public sealed record ImageMaterial(string Id, string Name, MaterialKind Kind, string Sha256,
    string? PersonId = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? Description = null)
{
    // The explicit description distinguishes an intentional text reference
    // from a legacy picture whose checksum was lost.
    [JsonIgnore] public bool TextOnly => Sha256 == "" && Description != null;
}

public sealed record ImagePlan
{
    public ImageMaterial[] Materials { get; init; } = [];
    // Null means the current selection carries forward. An explicit empty set
    // means the next scene must start without this frame's temporary materials.
    public ImageMaterial[]? Following { get; init; }
    public ImageBase? Canvas { get; init; }
    public ImageArea? Area { get; init; }
    public string? FocusId { get; init; }
    // Only the wearer survives removal of a focused outfit. Never put the
    // removed garment back into the prompt. Empty string means unassigned.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? MissingOutfitOwner { get; init; }
    // A local try-on may need only the original. Keep the cast for later frames.
    public bool CanvasOnly { get; init; }
    public ImageDirection? Direction { get; init; }
    [JsonIgnore] public bool HasContent => Materials.Length != 0 || Canvas != null || Direction != null || Following != null;
    [JsonIgnore] public ImageMaterial[] Carry => Following ?? Materials;

    internal static bool ValidMaterials(IEnumerable<ImageMaterial> items) =>
        items.All(m => m != null && Guid.TryParseExact(m.Id,"N",out _) && !string.IsNullOrWhiteSpace(m.Name)
            && Enum.IsDefined(m.Kind) && (m.TextOnly || m.Sha256 is { Length: 64 } && m.Sha256.All(char.IsAsciiHexDigit))
            && (m.PersonId == null || (m.Kind is MaterialKind.Outfit or MaterialKind.PersonView) && Guid.TryParseExact(m.PersonId,"N",out _)));

    // Validate storage independently of submit. An over-limit or unfinished
    // selection must still reopen so its owner can correct it.
    internal bool CanReopen() => Materials != null && ValidMaterials(Materials) &&
        (Following == null || ValidMaterials(Following)) &&
        (Canvas == null || Guid.TryParseExact(Canvas.Id,"N",out _) && Canvas.Sha256 is { Length: 64 } &&
            Canvas.Sha256.All(char.IsAsciiHexDigit)) &&
        (Area == null || Canvas != null && Area.IsValid(allowEmpty:true)) &&
        (Direction == null || Direction is { Camera: not null, Prop: not null, Facing: not null, Interaction: not null,
            Occlusion: not null, Positions: not null } && Direction.Positions.All(p => p is { Id: not null, Gaze: not null, Place: not null }));

    public static ImageMaterial[] AddTo(ImageMaterial[] materials, ImageMaterial[] additions)
    {
        var combined = materials.ToList();
        foreach (var item in additions)
        {
            combined.RemoveAll(m => m.Id == item.Id || item.Kind == MaterialKind.Outfit && item.PersonId != null
                && m.Kind == MaterialKind.Outfit && m.PersonId == item.PersonId);
            combined.Add(item);
        }
        return combined.ToArray();
    }

    private string? FocusedOutfitOwner => FocusId == null ? null : MissingOutfitOwner ??
        (Materials.FirstOrDefault(m=>m.Id==FocusId) is { Kind:MaterialKind.Outfit } old ? old.PersonId ?? "" : null);

    public bool ReassignsFocus(ImageMaterial[] selection)
    {
        if (FocusId==null || selection.FirstOrDefault(m=>m.Id==FocusId) is not { } picked) return false;
        if (FocusedOutfitOwner is { } owner)
            return picked.Kind!=MaterialKind.Outfit || (picked.PersonId ?? "")!=owner;
        // An older unresolved selector has no reliable record of the wearer.
        return picked.Kind==MaterialKind.Outfit && !Materials.Any(m=>m.Id==FocusId);
    }

    public ImagePlan SelectMaterials(ImageMaterial[] selection, bool carry)
    {
        var ids = selection.Select(m => m.Id).ToHashSet();
        if (ids.Count != selection.Length) throw new InvalidDataException("请移除重复素材。");
        // A deselected person cannot leave a second, implicit picture behind.
        // An outfit deliberately detached in the wardrobe has no PersonId.
        var removed = Materials.Where(m => m.Kind == MaterialKind.Person && !ids.Contains(m.Id))
            .Select(m => m.Id).ToHashSet();
        if (removed.Count != 0)
        {
            selection = selection.Where(m => m.PersonId == null || !removed.Contains(m.PersonId)).ToArray();
            ids = selection.Select(m => m.Id).ToHashSet();
        }
        var focus = FocusId;
        if (ReassignsFocus(selection))
            throw new InvalidDataException("这套造型是当前圈修的参考。请先在「调整选区」改选参考，再更换穿着者。");
        if (focus != null && !ids.Contains(focus))
        {
            // Null is an explicit request for all selected inputs. Keep a missing
            // selector unresolved until the user picks a replacement or opts in.
            if (FocusedOutfitOwner is { Length: > 0 } wearer)
            {
                var replacements = selection.Where(m => m.Kind == MaterialKind.Outfit && m.PersonId == wearer).ToArray();
                if (replacements.Length == 1) focus = replacements[0].Id;
            }
        }
        return this with
        {
            Materials = selection, Following = carry ? null : Carry,
            FocusId = focus,
            MissingOutfitOwner = focus != null && !ids.Contains(focus) ? FocusedOutfitOwner : null,
            Direction = Direction?.WithoutMissing(ids)
        };
    }

    public ImagePlan RestoreSelection(ImagePlan previous)
    {
        var restored = (this with { Following=previous.Following })
            .SelectMaterials(previous.Materials,previous.Following==null);
        if (restored.Direction is not { } live || previous.Direction is not { } dropped) return restored;
        var positions = live.Positions.Concat(dropped.Positions.Where(p=>
            !Materials.Any(m=>m.Id==p.Id) && !live.Positions.Any(other=>other.Id==p.Id) &&
            restored.Materials.Any(m=>m.Id==p.Id && m.Kind==MaterialKind.Person))).ToArray();
        return restored with { Direction=live with { Positions=positions } };
    }

    public IEnumerable<ImageMaterial> SelectedInputs()
    {
        if (CanvasOnly)
        {
            if (Canvas == null || Area == null || FocusId != null)
                throw new InvalidDataException("请在原画上重新指定选区和参考。");
            return [];
        }
        var focus = Materials.FirstOrDefault(x => x.Id == FocusId);
        if (FocusId != null && (focus == null || Area == null || MissingOutfitOwner != null))
            throw new InvalidDataException("指定的参考已移除。请在「调整选区」重新选择本次修正的参考。");
        return focus == null ? Materials : Materials.Where(m => m.Id == focus.Id || m.PersonId == focus.Id);
    }

    public static string PersonLabel(ImageMaterial person, ImageMaterial[] materials)
    {
        var namesakes = materials.Where(x => x.Kind == MaterialKind.Person && x.Name == person.Name).ToArray();
        return namesakes.Length < 2 ? person.Name : person.Name + "（人物" +
            (Array.FindIndex(namesakes, x => x.Id == person.Id) + 1) + "）";
    }

    public PreparedImage Prepare(string text)
    {
        var hashes = new List<string>();
        var labels = new List<string>();
        var excess = new List<string>();
        var rules = new List<string>();
        var sharedSlots = new HashSet<int>();
        int Include(string hash, string name)
        {
            if (hash is not { Length: 64 } || !hash.All(char.IsAsciiHexDigit))
                throw new InvalidDataException("素材校验信息不完整，请重新选择。" + name);
            hash = hash.ToLowerInvariant();
            int slot = hashes.IndexOf(hash) + 1;
            if (slot == 0) { hashes.Add(hash); labels.Add(name); slot = hashes.Count; }
            else sharedSlots.Add(slot);
            if (labels[slot-1] != name) labels[slot-1] += " / " + name;
            if (slot > 4) excess.Add(name);
            return slot;
        }
        if (Canvas != null)
        {
            if (!Guid.TryParseExact(Canvas.Id, "N", out _)) throw new InvalidDataException("原画标识无效。");
            Include(Canvas.Sha256, "原画");
            rules.Add(Area == null ? "图1是要修改的原画，按这次要求重新绘制。" :
                "以图1为底图，仅修改指定区域，保持构图、朝向、未指定的细节和画风。");
        }
        if (Area != null && (Canvas == null || !Area.IsValid()))
            throw new InvalidDataException("选区无效，请回到原图重新圈选。");
        var selected = SelectedInputs().ToArray();
        if (!ValidMaterials(selected) || selected.Select(m => m.Id).Distinct().Count() != selected.Length)
            throw new InvalidDataException("素材标识无效或重复，请重新选择。");
        if (selected.Where(m => m.Kind == MaterialKind.Outfit && m.PersonId != null)
            .GroupBy(m => m.PersonId).Any(g => g.Count() > 1))
            throw new InvalidDataException("同一个人只能选一套造型，请在素材中调整。");
        // Assign every active slot before describing its first use. An outfit
        // can precede the portrait that shares its picture, including the canvas.
        var inputs = selected.Select(m => (m, m.TextOnly ? 0 : Include(m.Sha256, m.Name))).ToArray();
        foreach (var (m, slot) in inputs)
        {
            bool shared = sharedSlots.Contains(slot);
            var owner = Materials.FirstOrDefault(x => x.Kind == MaterialKind.Person && x.Id == m.PersonId);
            string? person = owner == null ? null : PersonLabel(owner, Materials);
            var (role, restriction) = m.Kind switch
            {
                MaterialKind.Person => ("人物的脸、发型、肤色与体型，穿着以单独指定的造型或新描述为准", ""),
                MaterialKind.PersonView => ((person ?? "同一个人物") + "的补充角度和身形细节", "，不增加人物"),
                MaterialKind.Outfit => ((person == null ? "" : person + "的") + "服装、鞋履和配饰", "，不取模特长相"),
                MaterialKind.Scene => ("地点与环境", "，不沿用原有人物"),
                MaterialKind.Object => ("物件的外形、材质与标记", "，忽略无关的人和环境"),
                MaterialKind.Style => ("画风、光色与笔触", "，不沿用主体和场景"),
                MaterialKind.Layout => ("构图与空间布局", "，不沿用具体的人或物"),
                _ => throw new InvalidDataException("未知的素材用途。")
            };
            var label = m.Kind == MaterialKind.Person ? PersonLabel(m, Materials) : m.Name;
            string instruction = m.TextOnly ? m.Kind switch
            {
                MaterialKind.Person => "人物",
                MaterialKind.PersonView => (person ?? "人物") + "的补充角度",
                MaterialKind.Outfit => (person == null ? "" : person + "的") + "造型",
                MaterialKind.Scene => "场景",
                MaterialKind.Object => "物件",
                MaterialKind.Style => "画风",
                _ => "构图"
            } + $"「{label}」" : shared ? $"图{slot}「{label}」参考{role}" : $"图{slot}「{label}」只参考{role}{restriction}";
            if (shared && m.Kind == MaterialKind.Outfit)
                instruction += $"，保留{person ?? "穿着者"}原有的身份和长相";
            rules.Add(string.IsNullOrWhiteSpace(m.Description) ? instruction + "。" : instruction + "：" + m.Description);
        }
        if (excess.Count > 0)
            throw new InvalidDataException("每次最多 4 张不同的参考图，含原画。请先调整，超出的是 " + string.Join("、", excess));
        if (Direction != null && Area == null && Direction.Describe(Materials) is { Length: > 0 } direction)
            rules.Add(direction);
        if (rules.Count > 0 && !string.IsNullOrWhiteSpace(text)) rules.Add("这一次：" + text);
        return new(rules.Count == 0 ? text : string.Join("\n", rules), labels.ToArray(),
            hashes.Count == 0 ? null : new(hashes.ToArray(), Canvas?.Id, Area));
    }
}

public sealed record ImagePoint(double X, double Y);
public sealed record ImageInput(string[] References, string? SourceId, ImageArea? Area);
public sealed record ImageReceipt(string[] References, string RequestSha256, string VisionSha256,
    string? MaskSha256, string? RawSha256, int? Protected, int? Changed, int? RawOutside, int? OutsideChanged)
{
    public bool Matches(ImageInput input, string? requestHash, int pixels)
    {
        static bool Digest(string? hash) => hash is { Length: 64 } && hash.All(char.IsAsciiHexDigit);
        if (References == null || !References.SequenceEqual(input.References)
            || !Digest(RequestSha256) || RequestSha256 != requestHash || !Digest(VisionSha256)) return false;
        if (input.Area == null) return MaskSha256 == null && RawSha256 == null && Protected == null
            && Changed == null && RawOutside == null && OutsideChanged == null;
        return Digest(MaskSha256) && Digest(RawSha256) && OutsideChanged == 0 && Protected > 0 && Protected < pixels
            && Changed > 0 && Changed <= pixels - Protected && RawOutside >= 0 && RawOutside <= Protected;
    }
}

public sealed record ImageBase(string Id, string Sha256);
public sealed record PreparedImage(string Prompt, string[] Labels, ImageInput? Input);
public sealed record ImageDirection(string Camera, string Prop, string Facing, string Interaction, string Occlusion,
    ImagePosition[] Positions)
{
    public ImageDirection WithoutMissing(HashSet<string> ids) =>
        this with { Positions = Positions.Where(p => ids.Contains(p.Id)).ToArray() };

    public string Describe(ImageMaterial[] materials)
    {
        var instructions = new List<string>();
        if (Camera.Length > 0) instructions.Add("机位：" + Camera);
        foreach (var p in Positions)
        {
            var person = materials.FirstOrDefault(x => x.Id == p.Id);
            if (person == null) continue;
            instructions.Add($"{ImagePlan.PersonLabel(person, materials)}在画面{p.Place}" + (p.Gaze.Length == 0 ? "" : "，看向" + p.Gaze));
        }
        if (Prop.Length > 0) instructions.Add("道具：" + Prop + (Facing.Length == 0 ? "" : "，朝向" + Facing));
        else if (Facing.Length > 0) instructions.Add("朝向：" + Facing);
        if (Interaction.Length > 0) instructions.Add("动作和递接：" + Interaction);
        if (Occlusion.Length > 0) instructions.Add("前后遮挡：" + Occlusion);
        return string.Join("。", instructions);
    }
}

public sealed record ImagePosition(string Id, string Place, string Gaze);
