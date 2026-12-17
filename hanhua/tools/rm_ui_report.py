"""Static, offline report pages for Local AI game-image review."""

from __future__ import annotations

import base64
import html
from pathlib import Path
from typing import Any


def _theme() -> dict[str, str]:
    from rm_ui_appearance import read_theme

    return read_theme()


def _icon_data(value: object) -> str:
    """Embed only the trusted installed PNG selected by the theme adapter."""
    if not isinstance(value, str):
        return ""
    try:
        path = Path(value).resolve(strict=True)
        raw = path.read_bytes()
    except OSError:
        return ""
    if (
        path.suffix.lower() != ".png"
        or len(raw) > 1_000_000
        or not raw.startswith(b"\x89PNG\r\n\x1a\n")
    ):
        return ""
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def _reason(row: dict[str, Any]) -> str:
    # Keep the scanner's complete, authoritative mapping rather than copying it.
    from game_ui_review import REASONS

    parts = [REASONS.get(value, "未分类的复核原因") for value in row.get("reasons", [])]
    if row.get("alpha_changes"):
        parts.append(
            f"字形区域有 {row['alpha_changes']} 个像素的透明度变化，请在实际背景上核对"
        )
    if "translation_conflict" in row.get("reasons", []) and row.get("alternate_target"):
        parts.append(f"另一种译法为“{row['alternate_target']}”")
    return "／".join(parts) or "请核对译文和位置"


def _status(row: dict[str, Any]) -> str:
    return {"review": "待确认", "draft": "已生成预览", "same_text": "原文未变"}.get(
        row.get("status"), "仅识别"
    )


def _item(page: list[str], item: dict[str, Any], esc: Any, number: int) -> None:
    title = esc(item.get("path", "未命名图片"))
    if item.get("error"):
        page.append(
            f'<article class="issue"><h2>{title}<span class="state">读取失败</span></h2><p class="error">{esc(item["error"])}</p></article>'
        )
        return
    state = "已生成预览" if item.get("draft") else "待复核"
    quality = item.get("quality", {})
    page.append(f'<article id="asset-{number}"><h2>{title}<span class="state">{state}</span></h2>')
    if quality.get("block"):
        page.append('<p class="error">该预览有图像异常，请重新生成后再采用。</p>')
    for issue in quality.get("issues", []):
        row = issue.get("row")
        label = f"第 {row+1} 行 · " if isinstance(row, int) else ""
        page.append(f'<p class="instruction"><b>{label}{esc(issue["kind"])}</b>　{esc(issue["detail"])}</p>')
    page.append('<div class="media">')
    for label, field in (("原图", "original"), ("预览", "draft")):
        if image := item.get(field):
            value = esc(image)
            page.append(
                f'<figure><figcaption>{label}<small> 点击查看原尺寸</small></figcaption><a href="{value}"><img src="{value}" loading="lazy" alt="{label}"></a></figure>'
            )
    page.append(
        "</div><table><thead><tr><th>识别原文</th><th>中文译文</th><th>状态与原因</th></tr></thead><tbody>"
    )
    for row in item.get("rows", []):
        page.append(
            f"<tr><td>{esc(row.get('text', ''))}</td><td>{esc(row.get('target', ''))}</td><td>{esc(_status(row))}<br><small>{esc(_reason(row))}</small></td></tr>"
        )
    page.append("</tbody></table></article>")


def _style(p: dict[str, str]) -> str:
    return f"""
:root{{--rail:{p["rail"]};--paper:{p["canvas"]};--accent:{p["accent"]};--ink:{p["ink"]};--muted:{p["muted"]};--surface:{p["surface"]};--raised:{p["raised"]};--border:{p["border"]};--rail-text:{p["rail_text"]};--rail-muted:{p["rail_muted"]};--rail-selected:{p["rail_selected"]};--selection:{p["selection"]};--selection-text:{p["selection_text"]}}}
*{{box-sizing:border-box}}
html{{scroll-behavior:smooth}}
body{{margin:0;background:var(--paper);color:var(--ink);font:14px/1.6 "Microsoft YaHei UI","Microsoft YaHei",system-ui,sans-serif}}
::selection{{background:var(--selection);color:var(--selection-text)}}
.frame{{display:grid;grid-template-columns:198px minmax(0,1fr);min-height:100vh}}
aside{{background:var(--rail);color:var(--rail-text);padding:25px 18px;position:sticky;top:0;height:100vh;overflow:auto}}
.brand{{display:flex;align-items:center;gap:9px;margin-bottom:31px}}
.mark{{width:36px;height:36px;border-radius:10px;object-fit:contain;background:var(--raised)}}
.fallback{{display:grid;place-items:center;color:var(--accent);font:600 18px Georgia,serif}}
.wordmark{{font:600 22px/1 Georgia,"Songti SC",serif}}
.subbrand{{font-size:12px;color:var(--rail-muted);margin-top:3px}}
nav{{display:grid;gap:5px}}
nav a{{border-radius:10px;color:var(--rail-text);padding:9px 11px;text-decoration:none}}
nav a:hover,nav a:focus{{background:var(--rail-selected)}}
nav a:focus-visible{{outline:2px solid var(--rail-text);outline-offset:-2px}}
main{{width:100%;max-width:1200px;margin:0 auto;padding:26px clamp(22px,2.5vw,36px) 64px}}
.topline{{display:flex;gap:14px;align-items:center;border-bottom:1px solid var(--border);padding-bottom:21px;margin-bottom:20px}}
.topline b{{color:var(--ink);font-size:16px}}
.topline span,.lede,.resolved,small{{color:var(--muted)}}
.topline span{{font-size:15px;color:var(--ink)}}
h1{{font:600 23px/1.35 "Microsoft YaHei UI",sans-serif;margin:0 0 10px}}
.lede{{margin:0 0 13px}}
.instruction{{border-left:3px solid var(--accent);margin:0 0 17px;padding:2px 0 2px 11px}}
.priority{{display:grid;gap:7px;margin:12px 0 18px}}
.priority a{{color:var(--ink);overflow-wrap:anywhere;text-underline-offset:3px}}
.priority a:hover,.priority a:focus{{background:var(--surface)}}
article:target{{outline:2px solid var(--accent);outline-offset:2px}}
.stats{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:0 0 15px}}
.stat,article{{background:var(--raised);border:1px solid var(--border);border-radius:14px}}
.stat{{padding:13px 15px}}
.stat b{{display:block;font:600 22px/1.1 "Segoe UI",sans-serif;margin-bottom:6px}}
.stat span{{font-size:12px;color:var(--muted)}}
section{{scroll-margin-top:25px}}
.section-title{{font:600 18px/1.3 "Microsoft YaHei UI",sans-serif;margin:22px 0 12px}}
.resolved{{margin:0 0 15px}}
article{{margin:12px 0;padding:16px;box-shadow:0 1px 0 rgba(0,0,0,.02)}}
article h2{{font-size:15px;margin:0 0 12px;overflow-wrap:anywhere}}
.state{{display:inline-block;margin-left:8px;padding:2px 8px;border-radius:99px;color:var(--ink);background:var(--surface);border:1px solid var(--border);font-size:12px}}
.media{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin:0 0 18px}}
figure{{margin:0;background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:10px;overflow:hidden}}
figcaption{{font-size:13px;font-weight:600;margin-bottom:8px}}
img{{display:block;width:100%;max-height:430px;object-fit:contain;background:repeating-conic-gradient(#eee 0 25%,#fafafa 0 50%) 50%/18px 18px}}
table{{width:100%;border-collapse:collapse;table-layout:fixed}}
th,td{{padding:10px 8px;text-align:left;vertical-align:top;border-top:1px solid var(--border);overflow-wrap:anywhere}}
th{{font-size:12px;color:var(--muted)}}
td:nth-child(1){{width:29%}}
td:nth-child(2){{width:25%}}
.error{{overflow-wrap:anywhere;color:var(--ink);background:var(--surface);border-left:3px solid var(--accent);border-radius:8px;padding:12px 14px;margin:0}}
@media(max-width:700px){{.frame{{display:block}}
aside{{height:auto;position:static;padding:17px 19px}}
.brand{{margin:0 0 10px}}
.mark{{width:38px;height:38px}}
.wordmark{{font-size:24px}}
.subbrand{{display:none}}
nav{{grid-template-columns:repeat(4,minmax(0,1fr));gap:4px}}
nav a{{font-size:12px;padding:7px 5px;text-align:center}}
main{{padding:18px 15px 40px}}
.topline{{margin-bottom:15px;padding-bottom:13px}}
.stats{{gap:6px;margin-bottom:13px}}
.stat{{padding:9px 5px;text-align:center}}
.stat b{{font-size:19px}}
article{{padding:16px;border-radius:12px}}
.media{{grid-template-columns:1fr}}
td::before{{display:block;color:var(--muted);font-size:12px}}
td:first-child::before{{content:'识别原文'}}
td:nth-child(2)::before{{content:'中文译文'}}
td:nth-child(3)::before{{content:'状态与原因'}}
table,tbody,tr,th,td{{display:block;width:100%!important}}
thead{{display:none}}
td{{padding:7px 0;border-top:0}}
td:first-child{{border-top:1px solid var(--border);padding-top:12px}}}}

@media(prefers-reduced-motion:reduce){{html{{scroll-behavior:auto}}}}
"""


def render_entry(url: str) -> str:
    p = _theme()
    icon = _icon_data(p.get("icon"))
    safe = html.escape(url, quote=True)
    mark = (
        f'<img class="mark" src="{icon}" alt="Local AI">'
        if icon
        else '<span class="mark fallback">译</span>'
    )
    return f'''<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:"><title>Local AI · 贴图汉化报告</title><style>:root{{--paper:{p["canvas"]};--accent:{p["accent"]};--ink:{p["ink"]};--muted:{p["muted"]};--raised:{p["raised"]};--border:{p["border"]}}}*{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--paper);color:var(--ink);font:14px/1.6 "Microsoft YaHei UI",sans-serif}}main{{width:min(460px,calc(100% - 36px));background:var(--raised);border:1px solid var(--border);border-radius:16px;padding:29px}}.mark{{display:grid;place-items:center;width:34px;height:34px;border-radius:9px;object-fit:contain;background:var(--paper)}}.fallback{{color:var(--accent);font:600 17px Georgia,serif}}.brand,p{{color:var(--muted)}}.brand{{margin-top:8px;font-size:13px}}h1{{font:600 29px/1.15 Georgia,"Songti SC",serif;margin:20px 0 9px}}p{{margin:0 0 21px}}a{{display:inline-block;background:var(--accent);color:{p["accent_text"]};border-radius:9px;padding:10px 14px;text-decoration:none;font-weight:600}}</style><main>{mark}<div class="brand">Local AI　游戏汉化</div><h1>打开贴图汉化报告</h1><p>正在打开本轮扫描报告。如果没有自动跳转，请点击下方按钮。</p><a href="{safe}">查看贴图汉化报告</a></main><meta http-equiv="refresh" content="0;url={safe}"></html>'''


def render(out: Path, items: list[dict[str, Any]], summary: dict[str, Any]) -> Path:
    p = _theme()
    esc = lambda value: html.escape(str(value), quote=True)
    icon = _icon_data(p.get("icon"))
    errors = [item for item in items if item.get("error")]
    previews = [
        item
        for item in items
        if item.get("rows") and item.get("draft") and not item.get("error")
    ]
    reviews = [
        item
        for item in items
        if item.get("rows") and not item.get("draft") and not item.get("error")
    ]
    mark = (
        f'<img class="mark" src="{icon}" alt="Local AI">'
        if icon
        else '<div class="mark fallback">译</div>'
    )
    stats = (
        ("检查", summary.get("total", len(items))),
        ("文字候选", summary.get("with_candidates", 0)),
        ("预览", summary.get("draft_images", 0)),
        ("读取失败", summary.get("errors", len(errors))),
    )
    page = [
        f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:"><title>Local AI · 贴图汉化报告</title><style>{_style(p)}</style><body><div class="frame"><aside><div class="brand">{mark}<div><div class="wordmark">Local AI</div><div class="subbrand">本地工作台</div></div></div><nav aria-label="报告导航"><a href="#overview">概览</a><a href="#preview">预览 {len(previews)}</a><a href="#review">待复核 {len(reviews)}</a><a href="#errors">读取失败 {len(errors)}</a></nav></aside><main><div class="topline"><b>游戏汉化</b><span>／　扫描结果</span></div><section id="overview"><h1>贴图汉化报告</h1><p class="lede">本页记录本轮扫描结果。要采用、保留或撤销，请打开中文副本中的「复核游戏贴图」。</p><p class="instruction">点击图片查看原尺寸，核对译文、字形、位置和图标边缘。</p><div class="stats" aria-label="扫描摘要">"""
    ]
    page.extend(
        f'<div class="stat"><b>{esc(value)}</b><span>{esc(label)}</span></div>'
        for label, value in stats
    )
    page.append("</div>")
    numbers = {id(item): n for n,item in enumerate(items, 1)}
    priority = [i for i in items if i.get("quality",{}).get("priority") and i.get("rows") and not i.get("error")]
    if any("quality" in i for i in items):
        page.append(f'<h2 class="section-title">质检优先 · {len(priority)} 张</h2>')
        page.append('<p class="resolved">点击跳到对应贴图。只核对本轮候选与预览。短字、拟声和复杂背景请对照原图辨认。</p>')
        page.append('<div class="priority">')
        for item in sorted(priority, key=lambda i: not i["quality"].get("block")):
            labels = "、".join(dict.fromkeys(i["kind"] for i in item["quality"]["issues"] if i["priority"]))
            page.append(f'<a href="#asset-{numbers[id(item)]}">{esc(item["path"])}　·　{esc(labels)}</a>')
        page.append('</div>')
    if summary.get("resolved"):
        page.append(
            f'<p class="resolved">其中 {esc(summary["resolved"])} 张已沿用此前确认的决定，本轮没有重复识别。</p>'
        )
    page.append("</section>")
    for title, anchor, group in (
        ("已有预览", "preview", previews),
        ("待复核", "review", reviews),
        ("读取失败", "errors", errors),
    ):
        page.append(f'<section id="{anchor}"><h2 class="section-title">{title}</h2>')
        if group:
            for item in group:
                _item(page, item, esc, numbers[id(item)])
        else:
            page.append('<p class="resolved">本轮没有此类图片。</p>')
        page.append("</section>")
    page.append("</main></div></body></html>")
    target = out / "index.html"
    target.write_text("".join(page), encoding="utf-8")
    return target
