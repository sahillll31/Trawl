from __future__ import annotations

import csv
import html
import json
import os
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from .models import Candidate, CrawlConfig


def export_all(out_dir: str, candidates: list[Candidate], cfg: CrawlConfig) -> dict[str, str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    matches = [c for c in candidates if c.score >= cfg.min_score]
    matches.sort(key=lambda c: c.score, reverse=True)

    (out / "results.json").write_text(
        json.dumps(
            {
                "want": cfg.want,
                "seeds": cfg.seeds,
                "generated": datetime.now().isoformat(timespec="seconds"),
                "scored": len(candidates),
                "matches": len(matches),
                "min_score": cfg.min_score,
                "items": [c.to_dict() for c in candidates],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    _write_csv(out / "results.csv", matches)

    report = out / "report.html"
    report.write_text(_render(matches, cfg, len(candidates)), encoding="utf-8")

    return {
        "report": str(report.resolve()),
        "json": str((out / "results.json").resolve()),
        "csv": str((out / "results.csv").resolve()),
        "matches": str(len(matches)),
        "scored": str(len(candidates)),
    }


def _write_csv(path: Path, items: list[Candidate]) -> None:
    fields = ["score", "kind", "title", "url", "source_page", "image_url", "reason", "tags"]
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for c in items:
            writer.writerow(
                {
                    "score": c.score,
                    "kind": c.kind,
                    "title": c.title,
                    "url": c.url,
                    "source_page": c.source_page,
                    "image_url": c.image_url or "",
                    "reason": c.reason,
                    "tags": ", ".join(c.tags),
                }
            )


def _rel(path: str | None, out_dir: str) -> str | None:
    if not path:
        return None
    try:
        return os.path.relpath(path, out_dir).replace("\\", "/")
    except ValueError:
        return None


def _badge_class(score: float) -> str:
    if score >= 85:
        return "hot"
    if score >= 70:
        return "good"
    if score >= 55:
        return "mid"
    return "low"


def _card(item: Candidate, out_dir: str) -> str:
    e = html.escape
    thumb = _rel(item.thumb, out_dir)
    host = urlparse(item.url).netloc.replace("www.", "") or "link"
    kind_label = {"page": "page", "image": "component", "link": "link"}.get(item.kind, item.kind)

    if thumb:
        media = (
            f'<a class="shot" href="{e(item.url)}" target="_blank" rel="noopener">'
            f'<img loading="lazy" src="{e(thumb)}" alt="{e(item.title)}"></a>'
        )
    else:
        media = (
            f'<a class="shot noimg" href="{e(item.url)}" target="_blank" rel="noopener">'
            f'<span class="host">{e(host)}</span>'
            f'<span class="open">open {e(kind_label)} &rarr;</span></a>'
        )

    tags = "".join(f'<span class="tag">{e(t)}</span>' for t in item.tags[:6])
    source = ""
    if item.source_page and item.source_page != item.url:
        source = (
            f'<a class="source" href="{e(item.source_page)}" target="_blank" rel="noopener">'
            f"found on {e(urlparse(item.source_page).netloc)}</a>"
        )

    return f"""
    <article class="card" data-score="{item.score}" data-text="{e((item.title + ' ' + item.reason + ' ' + ' '.join(item.tags)).lower())}">
      {media}
      <div class="body">
        <div class="row">
          <span class="badge {_badge_class(item.score)}">{item.score:.0f}</span>
          <span class="kind">{e(kind_label)}</span>
          <span class="host-mini">{e(host)}</span>
        </div>
        <h2><a href="{e(item.url)}" target="_blank" rel="noopener">{e(item.title[:140]) or e(host)}</a></h2>
        <p class="reason">{e(item.reason)}</p>
        <div class="tags">{tags}</div>
        <div class="foot">
          <a class="btn" href="{e(item.url)}" target="_blank" rel="noopener">Open &rarr;</a>
          {source}
        </div>
      </div>
    </article>"""


def _render(items: list[Candidate], cfg: CrawlConfig, scored: int) -> str:
    e = html.escape
    cards = "\n".join(_card(c, cfg.out_dir) for c in items)
    seeds = " · ".join(e(urlparse(s).netloc) for s in cfg.seeds)
    if not items:
        cards = (
            '<p class="empty">Nothing scored above '
            f"{cfg.min_score:.0f}. Try lowering <code>--min-score</code>, raising "
            "<code>--max-pages</code>, or describing what you want in different words.</p>"
        )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>trawl · {e(cfg.want[:60])}</title>
<style>
  :root {{
    --bg: #0b0d10; --panel: #14181d; --line: #232a32; --text: #e8edf2;
    --muted: #8b98a6; --accent: #6ee7b7; --hot: #34d399; --good: #60a5fa;
    --mid: #fbbf24; --low: #94a3b8;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--text);
    font: 15px/1.5 ui-sans-serif, system-ui, "Segoe UI", Roboto, sans-serif; }}
  header {{ padding: 28px 32px 20px; border-bottom: 1px solid var(--line);
    background: linear-gradient(180deg, #12161b, #0b0d10); }}
  h1 {{ margin: 0 0 6px; font-size: 15px; letter-spacing: .14em; text-transform: uppercase;
    color: var(--accent); font-weight: 600; }}
  .want {{ margin: 0; font-size: 24px; font-weight: 650; letter-spacing: -.01em; max-width: 70ch; }}
  .meta {{ margin-top: 10px; color: var(--muted); font-size: 13px; display: flex; flex-wrap: wrap; gap: 16px; }}
  .meta b {{ color: var(--text); font-weight: 600; }}
  .controls {{ display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-top: 16px; }}
  .controls input[type=search] {{ flex: 1 1 260px; background: #0e1116; border: 1px solid var(--line);
    color: var(--text); padding: 9px 12px; border-radius: 9px; outline: none; }}
  .controls input[type=search]:focus {{ border-color: #3b4a58; }}
  .controls label {{ color: var(--muted); font-size: 13px; display: flex; gap: 8px; align-items: center; }}
  .controls input[type=range] {{ accent-color: var(--accent); }}
  main {{ padding: 24px 32px 60px; }}
  .grid {{ display: grid; gap: 18px; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); }}
  .card {{ background: var(--panel); border: 1px solid var(--line); border-radius: 14px;
    overflow: hidden; display: flex; flex-direction: column; transition: border-color .15s, transform .15s; }}
  .card:hover {{ border-color: #3a4652; transform: translateY(-2px); }}
  .shot {{ display: block; background: #0e1116; aspect-ratio: 16/10; overflow: hidden; }}
  .shot img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
  .shot.noimg {{ display: flex; flex-direction: column; justify-content: center; align-items: center;
    gap: 6px; text-decoration: none; aspect-ratio: 16/7; }}
  .shot.noimg .host {{ color: var(--muted); font-size: 12px; letter-spacing: .08em; text-transform: uppercase; }}
  .shot.noimg .open {{ color: var(--text); font-size: 14px; }}
  .body {{ padding: 14px 16px 16px; display: flex; flex-direction: column; gap: 8px; flex: 1; }}
  .row {{ display: flex; align-items: center; gap: 8px; }}
  .badge {{ font-weight: 700; font-size: 12px; padding: 2px 9px; border-radius: 999px; color: #07110d; }}
  .badge.hot {{ background: var(--hot); }}
  .badge.good {{ background: var(--good); color: #051120; }}
  .badge.mid {{ background: var(--mid); }}
  .badge.low {{ background: var(--low); }}
  .kind, .host-mini {{ font-size: 12px; color: var(--muted); }}
  .host-mini {{ margin-left: auto; }}
  h2 {{ margin: 2px 0 0; font-size: 15px; line-height: 1.35; }}
  h2 a {{ color: var(--text); text-decoration: none; }}
  h2 a:hover {{ text-decoration: underline; }}
  .reason {{ margin: 0; color: #b9c4cf; font-size: 13.5px; }}
  .tags {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .tag {{ font-size: 11px; color: #9fb0c0; border: 1px solid var(--line); padding: 1px 8px; border-radius: 999px; }}
  .foot {{ margin-top: auto; padding-top: 8px; display: flex; align-items: center; gap: 12px; }}
  .btn {{ display: inline-block; background: #1c2530; color: var(--accent); text-decoration: none;
    font-size: 12.5px; font-weight: 600; padding: 6px 12px; border-radius: 8px; border: 1px solid #2a3644; }}
  .btn:hover {{ background: #24303d; }}
  .source {{ font-size: 12px; color: var(--muted); text-decoration: none; }}
  .source:hover {{ color: var(--text); }}
  .empty {{ color: var(--muted); max-width: 60ch; }}
  code {{ background: #1a212a; padding: 1px 6px; border-radius: 5px; }}
</style>
</head>
<body>
<header>
  <h1>trawl results</h1>
  <p class="want">{e(cfg.want)}</p>
  <div class="meta">
    <span>Seeds: <b>{seeds}</b></span>
    <span>Matches: <b id="shown">{len(items)}</b> / {scored} scored</span>
    <span>Min score: <b>{cfg.min_score:.0f}</b></span>
  </div>
  <div class="controls">
    <input id="q" type="search" placeholder="Filter by title, reason, tag…">
    <label>Min score <input id="s" type="range" min="0" max="100" value="{cfg.min_score:.0f}"
      oninput="this.nextElementSibling.textContent=this.value"></label>
    <span id="sv">{cfg.min_score:.0f}</span>
  </div>
</header>
<main><div class="grid" id="grid">
{cards}
</div></main>
<script>
  const grid = document.getElementById('grid');
  const cards = [...grid.querySelectorAll('.card')];
  const q = document.getElementById('q');
  const s = document.getElementById('s');
  const shown = document.getElementById('shown');
  function apply() {{
    const term = q.value.trim().toLowerCase();
    const min = Number(s.value);
    let n = 0;
    for (const c of cards) {{
      const ok = Number(c.dataset.score) >= min && (!term || c.dataset.text.includes(term));
      c.style.display = ok ? '' : 'none';
      if (ok) n++;
    }}
    shown.textContent = n;
  }}
  q.addEventListener('input', apply);
  s.addEventListener('input', apply);
</script>
</body>
</html>
"""
