# trawl

Trawl a design site (Dribbble, Awwwards, Mobbin, Land-book, a component
library…) for the things you actually want, described in plain English. You get
back a ranked, visual gallery of **individual components/pages — each with its
own direct link**, so you can open the thing that caught your eye instead of
digging through the page it lives on.

```
trawl -u https://dribbble.com/tags/dashboard ^
      -w "dark analytics dashboard, charts, bento grid, subtle glow"
```

You get:

- `out/report.html` — browsable gallery: screenshot/thumbnail, score, why it matched, tags, **direct link**
- `out/results.csv` — same data for spreadsheets
- `out/results.json` — everything, including items below the score cutoff

## Install (Windows PowerShell)

```powershell
git clone https://github.com/sahillll31/Trawl.git
cd Trawl
python -m pip install -r requirements.txt
python -m playwright install chromium

# optional: get a `trawl` command on your PATH
python -m pip install -e .
```

## Run it

No API key needed — it falls back to keyword matching:

```powershell
python -m trawl -u https://news.ycombinator.com -w "python tooling" --no-ai
```

### Turn on AI + vision scoring (recommended)

Copy `.env.example` to `.env` and set a key. Any OpenAI-compatible endpoint works
(OpenAI, OpenRouter, Groq, Ollama, LM Studio…):

```ini
TRAWL_API_KEY=sk-...
TRAWL_BASE_URL=https://api.openai.com/v1
TRAWL_MODEL=gpt-4o-mini
TRAWL_VISION=1
```

Then just run:

```powershell
trawl -u https://www.awwwards.com/websites/portfolio/ -w "editorial portfolio, huge serif headline, asymmetric grid" --depth 1
```

With `TRAWL_VISION=1` the model sees the actual screenshot/thumbnail of each
candidate, so it judges the *design*, not just the words around it. Rough cost
with `gpt-4o-mini`: a few cents for ~100 items. Use a local Ollama model (e.g.
`llava`/`qwen2.5-vl`) to make it free.

## How it works

1. **Crawl** — Playwright renders each seed page (JS-heavy sites included),
   scrolls to trigger lazy images, and respects `robots.txt` and `--delay`.
2. **Harvest** — every page yields candidates of three kinds:
   - `page` — the page itself (viewport/full screenshot)
   - `image` — each meaningful image, linked to the component/detail page it sits in
   - `link` — text links, i.e. direct deep links to components and detail pages
3. **Score** — each candidate is sent to the judge with your request, its
   surrounding text, and (optionally) its image. The judge returns
   `score 0–100`, a reason, and tags. Keyword mode scores by term overlap instead.
4. **Report** — matches above `--min-score` are rendered into a gallery, sorted
   best-first, with filters.

Deduping, `www.`/trailing-slash normalisation, and asset filtering keep repeated
cards out of your results.

## Useful flags

| Flag | What it does |
| --- | --- |
| `-u, --url` | Seed URL. Repeatable: `-u a.com -u b.com` |
| `-w, --want` | What you're looking for (or `--want-file prompt.txt`) |
| `--max-pages` | Pages to crawl (default 25) |
| `--depth` | Follow links this many hops from the seed (default 1) |
| `--max-items` | Cap how many candidates get scored (default 140) |
| `--min-score` | Cutoff for the report (default 60 AI / 25 keyword) |
| `--no-ai` | Keyword-only scoring, no key needed |
| `--no-images` | Text-only, much faster and cheaper |
| `--no-vision` | Keep AI scoring but don't send images |
| `--allow-external` | Follow links off the seed domain |
| `--full-page` | Full-page screenshots rather than the first screen |
| `--headful` | Watch the browser work (handy when a site misbehaves) |
| `--out` | Output directory (default `out`) |

## Tips

- **Sites that block bots** (some Dribbble/Mobbin routes): try `--headful`, add a
  longer `--delay 2`, and crawl a listing page rather than the homepage.
- **Better requests beat more pages.** "SaaS pricing table with annual/monthly
  toggle and highlighted plan" scores far better than "pricing".
- **Wide crawls cost more.** `--depth 0` scores just the seed page; `--depth 1`
  follows its links. `--no-images` cuts vision cost to near zero.
- Be a good citizen: keep `--delay`, keep `--max-pages` sane, and check the
  site's terms before scraping at scale. This tool is for research and
  inspiration, not bulk re-hosting.

## Layout

```
Trawl/
├─ trawl/
│  ├─ cli.py       # argument parsing + summary
│  ├─ crawler.py   # Playwright crawl, candidate harvesting, robots
│  ├─ extract.py   # in-page JS extraction + image/screenshot helpers
│  ├─ score.py     # AI (vision) judge + keyword fallback
│  ├─ report.py    # HTML gallery / CSV / JSON export
│  ├─ models.py    # dataclasses
│  └─ env.py       # tiny .env loader
├─ pyproject.toml
├─ requirements.txt
└─ .env.example
```
