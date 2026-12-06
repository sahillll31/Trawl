from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .crawler import Scout
from .env import load_dotenv
from .models import CrawlConfig
from .report import export_all
from .score import make_judge


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="trawl",
        description="Crawl a website and surface UI/UX pieces that match what you describe.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""examples:
  trawl -u https://dribbble.com/tags/dashboard -w "dark analytics dashboard with charts"
  trawl -u https://www.awwwards.com/websites/portfolio/ -w "editorial portfolio, big type, grid" --depth 1
  trawl -u https://news.ycombinator.com -w "python tooling" --no-ai
  trawl web                     # browser UI on http://127.0.0.1:8000
""",
    )
    p.add_argument("-u", "--url", action="append", default=[], help="seed URL (repeatable)")
    p.add_argument("-w", "--want", default="", help="what you are looking for, in plain English")
    p.add_argument("--want-file", help="read the description from a text file")
    p.add_argument("--max-pages", type=int, default=25, help="pages to crawl (default 25)")
    p.add_argument("--depth", type=int, default=1, help="link depth from the seeds (default 1)")
    p.add_argument("--max-items", type=int, default=140, help="max candidates to score (default 140)")
    p.add_argument("--min-score", type=float, default=None, help="only show matches at or above this")
    p.add_argument("--no-ai", action="store_true", help="keyword matching only (no API key needed)")
    p.add_argument("--no-images", action="store_true", help="skip screenshots/image downloads")
    p.add_argument("--no-vision", action="store_true", help="send text only to the model")
    p.add_argument("--allow-external", action="store_true", help="follow links off the seed domain")
    p.add_argument("--ignore-robots", action="store_true", help="do not honour robots.txt")
    p.add_argument("--delay", type=float, default=0.6, help="seconds between page loads (default 0.6)")
    p.add_argument("--timeout", type=int, default=30, help="page timeout in seconds (default 30)")
    p.add_argument("--workers", type=int, default=4, help="parallel scoring calls (default 4)")
    p.add_argument("--full-page", action="store_true", help="full-page screenshots instead of viewport")
    p.add_argument("--headful", action="store_true", help="show the browser window")
    p.add_argument("--out", default="out", help="output directory (default ./out)")
    p.add_argument("--model", default=None, help="chat model id (env TRAWL_MODEL)")
    p.add_argument("--base-url", default=None, help="OpenAI-compatible base URL (env TRAWL_BASE_URL)")
    p.add_argument("--api-key", default=None, help="API key (env TRAWL_API_KEY)")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list[:1] == ["web"]:
        from .web import serve

        return serve(args_list[1:])

    load_dotenv(Path.cwd() / ".env")
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    args = build_parser().parse_args(argv)

    want = args.want.strip()
    if args.want_file:
        want = Path(args.want_file).read_text(encoding="utf-8").strip()
    if not want:
        print("error: tell me what you want with -w \"...\" (or --want-file)", file=sys.stderr)
        return 2

    seeds = []
    for raw in args.url:
        raw = raw.strip()
        if not raw:
            continue
        seeds.append(raw if raw.startswith(("http://", "https://")) else "https://" + raw)
    if not seeds:
        print("error: give at least one seed with -u https://...", file=sys.stderr)
        return 2

    base_url = args.base_url or os.environ.get("TRAWL_BASE_URL", "https://api.openai.com/v1")
    model = args.model or os.environ.get("TRAWL_MODEL", "gpt-4o-mini")
    vision = not args.no_vision and os.environ.get("TRAWL_VISION", "1") != "0"

    judge = make_judge(args.no_ai, args.api_key, base_url, model, vision)

    min_score = args.min_score
    if min_score is None:
        min_score = 25.0 if judge.name == "keyword" else 60.0

    cfg = CrawlConfig(
        seeds=seeds,
        want=want,
        max_pages=max(1, args.max_pages),
        depth=max(0, args.depth),
        max_items=max(1, args.max_items),
        min_score=min_score,
        images=not args.no_images,
        vision=vision,
        allow_external=args.allow_external,
        ignore_robots=args.ignore_robots,
        delay=max(0.0, args.delay),
        timeout=max(5, args.timeout),
        workers=max(1, args.workers),
        headful=args.headful,
        full_page=args.full_page,
        out_dir=args.out,
    )

    print(f"\n  trawl · {judge.name} judge" + (f" · {model}" if judge.name == "ai" else ""))
    print(f"  want: {want[:100]}")
    print(f"  seeds: {', '.join(seeds)}")
    print(f"  pages<= {cfg.max_pages}, depth {cfg.depth}, min score {cfg.min_score:.0f}\n")

    candidates = Scout(cfg, judge).run()
    stats = export_all(cfg.out_dir, candidates, cfg)

    matches = [c for c in candidates if c.score >= cfg.min_score]
    print(f"\n  {stats['matches']} matches / {stats['scored']} scored")
    for item in matches[:8]:
        title = (item.title or item.url)[:70]
        print(f"   {item.score:5.1f}  {item.kind:5s}  {title}")
        print(f"          {item.url}")
    print(f"\n  Report : {stats['report']}")
    print(f"  JSON   : {stats['json']}")
    print(f"  CSV    : {stats['csv']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
