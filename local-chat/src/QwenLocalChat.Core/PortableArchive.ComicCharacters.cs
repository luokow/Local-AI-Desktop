using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed partial class PortableArchive
{
    // Historical credit must survive renamed pages and reassigned speakers.
    // It is displayed as evidence, never used to resolve a path or reassign a line.
    private static void CheckExampleOrigin(JsonObject origin)
    {
        Require(ExactFields(origin, "file", "page_number", "box_number", "ocr_record", "text",
            "character_id", "character_name", "character_label")
            && Value(origin, "file") is { } name && ComicLiteral(name) && SafeName(name)
            && HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(name))
            && origin["page_number"]?.GetValue<int>() is > 0
            && (origin["ocr_record"] == null || origin["ocr_record"]!.GetValue<int>() > 0)
            && IsDigest(Value(origin, "text")) && origin.ContainsKey("box_number"));
        Require(origin["box_number"]?.GetValueKind() switch
        {
            JsonValueKind.String => Regex.IsMatch(Value(origin, "box_number")!, @"\A手[0-9]+\z", RegexOptions.NonBacktracking),
            JsonValueKind.Number => origin["box_number"]!.GetValue<int>() >= 0,
            null => origin["ocr_record"] != null,
            _ => false
        });
        if (origin.ContainsKey("character_id") || origin.ContainsKey("character_name") || origin.ContainsKey("character_label"))
            Require(ComicId(Value(origin, "character_id")) && CharacterWord(Value(origin, "character_name"))
                && CharacterLine(Value(origin, "character_label"), 40));
    }

    private static bool CharacterLine(string? value, int count) => value != null && ComicLiteral(value, true)
        && value.EnumerateRunes().Count() <= count && !value.Any(char.IsControl);

    private static bool CharacterWord(string? value, bool optional = false) =>
        value != null && CharacterLine(value, 48) && value == value.Trim() && (optional || value.Length != 0)
        && !value.Any(@"\|#=<>%{}[]".Contains) && !value.Contains("@@") && !value.Contains("->");

    // Only the canonical form persisted by character_memory.profile is portable.
    private static void CheckComicCharacters(JsonObject cast)
    {
        var assigned = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var (id, data) in cast)
        {
            var p = ObjectOf(data);
            var source = Value(p, "source");
            var forms = Value(p, "forms");
            Require(ComicId(id) && id == Value(p, "id") && ExactFields(p, "id", "source", "target",
                "previous", "label", "style", "forms", "auto", "voices", "mentions")
                && CharacterWord(source) && CharacterWord(Value(p, "target")) && CharacterWord(Value(p, "previous"), true)
                && CharacterLine(Value(p, "label"), 40) && CharacterLine(Value(p, "style"), 100)
                && p["auto"]?.GetValueKind() is JsonValueKind.True or JsonValueKind.False
                && forms != null && ComicLiteral(forms, true));
            var seen = new HashSet<string> { source! };
            if (forms.Length != 0)
            {
                foreach (var line in forms.Split('\n'))
                {
                    var pair = line.Split('=', 2);
                    var key = pair[0].StartsWith('@') ? pair[0][1..] : pair[0];
                    Require(pair.Length == 2 && CharacterWord(key) && key[0] is not ('@' or '＠')
                        && seen.Count <= 12 && seen.Add(key));
                    var targets = pair[1].Split('|', 2);
                    Require(targets.All(t => CharacterWord(t)));
                }
            }
            foreach (var field in new[] { "voices", "mentions" })
            {
                Require(p[field] is JsonArray);
                var anchors = field == "voices" ? assigned : new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach (var entry in p[field]!.AsArray())
                {
                    var stamp = entry?.GetValue<string>();
                    Require(IsDigest(stamp) && anchors.Add(stamp!));
                }
            }
        }
    }
}
