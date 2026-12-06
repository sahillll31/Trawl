# trawl

Point trawl at a design site, describe what you're hunting for in plain English,
and get a ranked, visual gallery of **individual components and pages — each
with its own direct link**. Use it from the terminal or from a small web app.

```
trawl -u https://dribbble.com/tags/dashboard ^
      -w "dark analytics dashboard, charts, bento grid, subtle glow"
```

![trawl web UI](docs/ui-home.png)

## Install

```powershell
git clone https://github.com/sahillll31/Trawl.git
cd Trawl
python -m pip install -r requirements.txt
python -m playwright install chromium

# optional: `trawl` on your PATH
python -m pip install -e .
```

## Use it

### Web app

```powershell
trawl web            # or: python -m trawl web
```

Opens `http://127.0.0.1:8000`: type or paste one or more sites, describe the
thing, press **Run trawl**. You get live crawl/scoring progress, then a filterable
gallery. Each run is shareable (`#job=<id>`) and also leaves a static report.

```powershell
trawl web --host 0.0.0.0 --port 8000 --no-browser   # server mode
```

### CLI

```powershell
python -m trawl -u https://www.awwwards.com/websites/portfolio/ `
                -w "editorial portfolio, huge serif type, asymmetric grid" `
                --max-pages 20 --depth 1
```

Either way you get:

- `report.html` — browsable gallery: screenshot, score, why it matched, tags, **direct link**
- `results.csv` — same data for spreadsheets
- `results.json` — everything, including below-cutoff items

## Turn on AI + vision scoring

Without a key trawl falls back to keyword matching, which is fast but blunt. Add
any OpenAI-compatible endpoint (OpenAI, OpenRouter, Groq, Ollama, LM Studio):

```ini
TRAWL_API_KEY=sk-...
TRAWL_BASE_URL=https://api.openai.com/v1
TRAWL_MODEL=gpt-4o-mini
TRAWL_VISION=1
```

With `TRAWL_VISION=1` the model sees the screenshot of each candidate, so it
judges the design rather than the surrounding words. A few cents per 100 items on
`gpt-4o-mini`; free with a local vision model.

Other env vars: `TRAWL_RUNS` (run storage, default `runs/`), `TRAWL_PASSWORD` +
`TRAWL_USER` (HTTP basic auth for the web app).

## Deploy

The image is a Dockerfile with Chromium ready to go.

```powershell
docker build -t trawl .
docker run -p 8000:8000 --env-file .env -v trawl-runs:/data/runs trawl
```

Or with Compose (mounts `./.env` and a named volume for runs):

```powershell
docker compose up --build
```

**Render:** push the repo, create a Blueprint from `render.yaml`, then set
`TRAWL_API_KEY` and `TRAWL_PASSWORD` in the dashboard. The plan needs enough RAM
for Chromium — the 512MB starter may OOM during a crawl; bump it if so.

**Fly / Railway / any Docker host:** same image, expose `$PORT`, mount a volume at
`/data/runs` if you want runs to survive restarts.

Things to know when it's public:

- One crawl runs at a time per process (Chromium is heavy); jobs queue.
- Set `TRAWL_PASSWORD` — anyone with the URL can otherwise spend your API credits.
- Runs are stored under `TRAWL_RUNS`, one folder per job with its report and thumbnails.
- `GET /api/health` is there for health checks; interactive API docs at `/api/docs`.

## How it works

1. **Crawl** — Playwright renders each page (JS sites included), scrolls to load
   lazy images, retries once on an empty render, and respects `robots.txt` and `--delay`.
2. **Harvest** — each page yields candidates:
   - `page` — the page itself (screenshot)
   - `image` — meaningful images, linked to the component/detail page they sit in
   - `link` — text links, i.e. direct deep links
3. **Score** — each candidate goes to the judge with your request, its context,
   and optionally its image. The judge returns `score 0–100`, a reason, and tags.
   Keyword mode scores by term overlap instead.
4. **Report** — matches render into a gallery, sorted best-first, with filters.

Deduping (by link + label, so thumb/hover pairs collapse), URL normalisation and
asset filtering keep repeated cards out.

## Flags

| Flag | What it does |
| --- | --- |
| `-u, --url` | Seed URL. Repeatable |
| `-w, --want` | What you're looking for (or `--want-file prompt.txt`) |
| `--max-pages` | Pages to crawl (default 25) |
| `--depth` | Follow links this many hops (default 1, `0` = seed only) |
| `--max-items` | Cap how many candidates get scored (default 140) |
| `--min-score` | Cutoff for the static report (default 60 AI / 25 keyword) |
| `--no-ai` | Keyword-only scoring |
| `--no-images` | Text-only, faster and cheaper |
| `--no-vision` | Keep AI scoring but don't send images |
| `--allow-external` | Follow links off the seed domain |
| `--full-page` | Full-page screenshots |
| `--headful` | Watch the browser (helpful when a site blocks headless) |
| `--out` | Output directory (default `out`) |

## Dogfooding

We used trawl to design trawl's own web UI. The write-up — what it surfaced, what
broke, and the fixes that came out of it — is in
[docs/evaluation.md](docs/evaluation.md).

## Tips

- **Blocked sites** (some Dribbble/Mobbin routes): try `--headful`, `--delay 2`,
  and a listing page instead of the homepage.
- **Better requests beat more pages.** "SaaS pricing table with annual/monthly
  toggle and a highlighted plan" scores far better than "pricing".
- **Wide crawls cost more.** `--depth 0` scores just the seed page. `--no-images`
  makes vision cost near zero.
- Keep the crawl polite: sane `--delay`, sane `--max-pages`, and check the site's
  terms. This is for research and inspiration, not bulk re-hosting.

## Layout

```
Trawl/
├─ trawl/
│  ├─ cli.py        # argument parsing + summary
│  ├─ crawler.py    # Playwright crawl, candidate harvesting, robots
│  ├─ extract.py    # in-page JS extraction + image/screenshot helpers
│  ├─ score.py      # AI (vision) judge + keyword fallback
│  ├─ report.py     # HTML gallery / CSV / JSON export
│  ├─ web.py        # FastAPI app, job runner, API
│  ├─ webapp/       # index.html, style.css, app.js
│  └─ models.py     # dataclasses
├─ docs/evaluation.md
├─ Dockerfile
├─ docker-compose.yml
├─ render.yaml
├─ pyproject.toml
└─ requirements.txt
```
