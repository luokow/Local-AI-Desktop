"""Explicit task terms, applied only to an exact source at a proven RPG location."""
import json


def applied(review, row):
    """Only an effective location rule takes precedence over a batch suggestion."""
    return (row.get("contextual", False) and row["kind"] != "bubble"
            and review._initial(row["source"], row["location"]).get("origin") == "context_term")


def parse(glossary):
    rules = []
    for line in str(glossary or "").splitlines():
        if not line.startswith("#@context "):
            continue
        try:
            row = json.loads(line[len("#@context "):])
            if not isinstance(row, dict) or not isinstance(row.get("source"), str) or not row["source"].strip():
                continue
            if any(not isinstance(row.get(key, ""), str) for key in ("target", "speaker", "scene", "note")):
                continue
            if type(row.get("keep", False)) is not bool or not (row.get("speaker", "").strip() or row.get("scene", "").strip()):
                continue
            if not row.get("keep") and not row.get("target", "").strip():
                continue
            rules.append(row)
        except (ValueError, TypeError):
            continue
    return rules


def decisions(glossary, locations, pending, translations, protected=()):
    import position_translation
    rules = parse(glossary)
    protected = set(protected)
    result, conflicts = {}, 0
    for source in pending:
        if source in protected or source not in translations:
            continue
        for loc in locations.get(source, []):
            candidates = [r for r in rules if r["source"] == source
                          and (not r.get("speaker") or r["speaker"] == (loc.get("speaker") or ""))
                          and (not r.get("scene") or r["scene"] in (loc.get("file"), loc.get("owner")))]
            values = {source if r.get("keep") else r["target"] for r in candidates}
            if len(values) > 1:
                conflicts += 1
                continue
            if not values:
                continue
            value = next(iter(values))
            from rm_text_review import validate_translation
            try:
                validate_translation(source, value)
            except ValueError:
                conflicts += 1
                continue
            result[position_translation.game_key(source, loc)] = dict(
                origin="context_term", base=translations[source], translation=value)
    return result, conflicts
