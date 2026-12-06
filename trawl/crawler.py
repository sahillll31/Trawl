from __future__ import annotations

import hashlib
import threading
import time
import urllib.robotparser
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

from .extract import EXTRACT_JS, fetch_image, is_page_like, save_screenshot, settle
from .models import Candidate, CrawlConfig


def normalize(url: str) -> str:
    url, _ = urldefrag(url)
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/") or "/"
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme}://{host}{path}{query}"


def same_site(a: str, b: str) -> bool:
    return normalize(a).split("/")[2] == normalize(b).split("/")[2]


def thumb_name(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()[:16] + ".jpg"


class Scout:
    def __init__(self, cfg: CrawlConfig, judge, log=print) -> None:
        self.cfg = cfg
        self.judge = judge
        self.log = log
        self.out = Path(cfg.out_dir)
        self.thumbs = self.out / "thumbs"
        self.thumbs.mkdir(parents=True, exist_ok=True)
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._lock = threading.Lock()
        self._scored = 0
        self._total = 0

    # ---------- crawl ----------

    def run(self) -> list[Candidate]:
        from playwright.sync_api import sync_playwright

        seeds = [u for u in self.cfg.seeds if u.strip()]
        visited: set[str] = set()
        queue = deque((u, 0) for u in seeds)
        candidates: list[Candidate] = []

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not self.cfg.headful)
            context = browser.new_context(
                viewport={"width": 1440, "height": 900},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
                ),
                locale="en-US",
            )
            page = context.new_page()
            page.set_default_timeout(self.cfg.timeout * 1000)

            pages_done = 0
            try:
                while queue and pages_done < self.cfg.max_pages:
                    raw_url, depth = queue.popleft()
                    url = normalize(raw_url)
                    if url in visited:
                        continue
                    visited.add(url)
                    if not self._allowed(url):
                        self.log(f"  - skipped (robots.txt): {url}")
                        continue

                    pages_done += 1
                    label = f"[{pages_done}/{self.cfg.max_pages}]"
                    data = None
                    for attempt in (1, 2):
                        try:
                            page.goto(url, wait_until="domcontentloaded")
                            settle(page)
                            data = page.evaluate(EXTRACT_JS)
                            empty = (
                                not data["page"]["title"].strip()
                                and not data["images"]
                                and len(data["links"]) < 3
                            )
                            if empty and attempt == 1:
                                raise RuntimeError("empty render")
                            break
                        except Exception as exc:
                            data = None
                            if attempt == 1:
                                time.sleep(1.5)
                            else:
                                self.log(f"{label} failed  {url}  ({type(exc).__name__})")
                    if data is None:
                        continue

                    new_items, follow = self._build(url, data, page, context, depth)
                    candidates.extend(new_items)
                    for link in follow:
                        if link not in visited and pages_done + len(queue) < self.cfg.max_pages * 3:
                            queue.append((link, depth + 1))
                    self.log(
                        f"{label} {data['page']['title'][:60] or url}  "
                        f"-> {len(new_items)} items"
                    )
                    time.sleep(self.cfg.delay)
            finally:
                context.close()
                browser.close()

        candidates = self._dedupe(candidates)
        if len(candidates) > self.cfg.max_items:
            self.log(
                f"  trimming {len(candidates)} candidates to --max-items {self.cfg.max_items}"
            )
            candidates = candidates[: self.cfg.max_items]

        self.log(f"Scoring {len(candidates)} items with {self.judge.name} judge ...")
        self._total = len(candidates)
        self._score_all(candidates)
        candidates.sort(key=lambda c: c.score, reverse=True)
        return candidates

    def _build(
        self, page_url: str, data: dict, page, context, depth: int
    ) -> tuple[list[Candidate], list[str]]:
        cfg = self.cfg
        info = data.get("page", {})
        items: list[Candidate] = []
        seen: set[str] = set()

        # 1) The page itself (screenshot = visual evidence).
        if cfg.images:
            shot = self.thumbs / thumb_name("page:" + page_url)
            size = save_screenshot(page, shot, full_page=cfg.full_page)
            if size:
                items.append(
                    Candidate(
                        kind="page",
                        url=page_url,
                        title=info.get("title", "") or page_url,
                        context=self._page_context(info),
                        image_url=data.get("heroImg"),
                        thumb=str(shot),
                        source_page=page_url,
                    )
                )
        else:
            items.append(
                Candidate(
                    kind="page",
                    url=page_url,
                    title=info.get("title", "") or page_url,
                    context=self._page_context(info),
                    source_page=page_url,
                )
            )

        # 2) Images -> each one links to its own component / detail page when possible.
        image_links: set[str] = set()
        seen_cards: set[tuple[str, str]] = set()
        for img in data.get("images", [])[:24]:
            img_url = img.get("url")
            if not img_url or img_url in seen:
                continue
            seen.add(img_url)
            link = img.get("link") or page_url
            image_links.add(normalize(link))
            # One card can expose several image URLs (thumb + hover). Keep the first.
            label = (
                img.get("alt") or img.get("context", "")[:90] or info.get("title") or ""
            ).strip()[:140]
            card_key = (normalize(link), label.lower())
            if label and card_key in seen_cards:
                continue
            seen_cards.add(card_key)
            cand = Candidate(
                kind="image",
                url=link,
                title=label,
                context=img.get("context", ""),
                image_url=img_url,
                source_page=page_url,
            )
            if cfg.images:
                dest = self.thumbs / thumb_name(img_url)
                if not dest.is_file():
                    if fetch_image(context, img_url, dest) is None:
                        continue
                cand.thumb = str(dest)
            items.append(cand)

        # 3) Text links -> direct deep links to components / pages.
        for link in data.get("links", [])[:40]:
            href = link.get("url", "")
            if not href or href in seen or normalize(href) == normalize(page_url):
                continue
            # Skip duplicates already represented by a visual card.
            if link.get("hasImage") and normalize(href) in image_links:
                continue
            seen.add(href)
            items.append(
                Candidate(
                    kind="link",
                    url=href,
                    title=link.get("text", "").strip()[:140],
                    context=link.get("context", ""),
                    source_page=page_url,
                )
            )

        # 4) Which links to crawl next.
        follow: list[str] = []
        if depth < cfg.depth:
            for item in items:
                target = item.url
                if not target or not target.startswith("http"):
                    continue
                if normalize(target) == normalize(page_url):
                    continue
                if not cfg.allow_external and not same_site(target, page_url):
                    continue
                if not is_page_like(target):
                    continue
                follow.append(normalize(target))

        return items, follow

    @staticmethod
    def _page_context(info: dict) -> str:
        parts = [info.get("description", "")]
        headings = info.get("headings") or []
        if headings:
            parts.append(" | ".join(headings))
        parts.append(info.get("text", "")[:1500])
        return "  ".join(p for p in parts if p)[:2200]

    # ---------- links / robots ----------

    def _allowed(self, url: str) -> bool:
        if self.cfg.ignore_robots:
            return True
        host = urlparse(url).netloc
        rp = self._robots.get(host)
        if rp is None and host not in self._robots:
            rp = self._fetch_robots(url)
            self._robots[host] = rp
        if rp is None:
            return True
        return rp.can_fetch("*", url)

    def _fetch_robots(self, url: str):
        parsed = urlparse(url)
        try:
            import urllib.request

            req = urllib.request.Request(
                f"{parsed.scheme}://{parsed.netloc}/robots.txt",
                headers={"User-Agent": "trawl/0.1"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse(resp.read().decode("utf-8", "ignore").splitlines())
                return rp
        except Exception:
            return None

    # ---------- scoring ----------

    @staticmethod
    def _dedupe(items: list[Candidate]) -> list[Candidate]:
        seen: set[str] = set()
        out: list[Candidate] = []
        for item in items:
            key = item.key()
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
        return out

    def _score_all(self, items: list[Candidate]) -> None:
        workers = max(1, min(self.cfg.workers, 8))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(self.judge.judge, item, self.cfg.want): item for item in items}
            for fut in as_completed(futures):
                item = futures[fut]
                try:
                    score, reason, tags = fut.result()
                except Exception as exc:
                    score, reason, tags = 0.0, f"scoring failed: {exc}", []
                item.score, item.reason, item.tags = score, reason, tags
                with self._lock:
                    self._scored += 1
                    if self._scored % 10 == 0 or self._scored == self._total:
                        self.log(f"  scored {self._scored}/{self._total}")
