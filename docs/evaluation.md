# Dogfooding: can trawl design trawl?

*Run: 2026-12-07 · commit `099e4cc` · keyword judge (no API key) · brief:*

> "dark developer-tool web app: url input, prompt box, live crawl progress,
> dense screenshot gallery, score badges, sidebar filters, monospace accents,
> restrained borders"

Seeds: `mobbin.com/browse/web/apps`, `siteinspire.com`,
`awwwards.com/websites/web-interactive`. Pages: 3, depth 0, min score 0.

## What it found

| Site | Candidates | Notes |
| --- | --- | --- |
| Mobbin | 50 | Desktop app screens: Linear, Stripe, Luma, Perplexity |
| Siteinspire | 55 | Live site screenshots with working outbound links |
| Awwwards | **1**, then **32** on retry | Transient empty render — no retry logic at the time |

Harvest quality was good: screenshots were real, correctly titled, and mostly
representative of the page. The static report was immediately browsable.

## What failed

1. **Ranking.** With keyword scoring every candidate landed at 5–14/100 and
   ranked on words like "screenshot" and "web". The top result was a book design
   site for a request about dashboards. Keyword overlap cannot judge design.
2. **Duplicate cards.** Mobbin exposes a thumbnail *and* a hover image for the
   same card, so "Visitors screenshot" appeared twice.
3. **Dead direct links on Mobbin.** Cards are buttons with JS routing, not
   `<a href>`, so every Mobbin result linked back to the listing page. The
   harvester can only surface links the DOM actually contains.
4. **No retry.** Awwwards rendered empty once and produced a single page
   candidate; the same URL produced 32 images on a manual retry.
5. **Tag noise.** "screenshot" and "web" leaked in as tags from alt text.

## Fixes shipped with the web UI

- Retry a page once when the render is empty (title, images and links all empty).
- Dedupe cards by `(link, label)` instead of image URL, so thumb/hover pairs collapse.
- Flatten transparent images onto the dark background instead of warning.
- Keywords are treated as a *fallback*; the UI says so loudly when no key is set.

Still open: deep-link extraction for JS-routed cards (needs a click-based
harvester) and visual ranking (needs `TRAWL_API_KEY`).

## Design decisions taken from the references

| Reference | What it contributed |
| --- | --- |
| Linear (Mobbin) | Dark rail + content split, restrained borders |
| Luma settings (Mobbin) | Airy form spacing, quiet labels |
| Stripe (Mobbin) | Typographic hierarchy over decoration |
| Siteinspire | Dense thumbnail grid, hover affordance |
| Berry eReader | One serif accent (the wordmark) against a technical UI |

## How to measure it properly next

Run the same brief with vision scoring and a key, then score **precision@10**:
how many of the top 10 cards a designer would actually use. Record it per site.
Anything below 5/10 means the prompt, the seed choice, or the judge needs work —
not more crawler throughput.

```powershell
$env:TRAWL_API_KEY = "sk-..."
python -m trawl -u https://mobbin.com/browse/web/apps -u https://www.siteinspire.com `
  -w "dark developer-tool web app: sidebar filters, dense gallery, mono labels" `
  --max-pages 3 --depth 0 --min-score 60 --out out\eval-vision
```
