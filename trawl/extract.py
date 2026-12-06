from __future__ import annotations

import io
import re
from pathlib import Path

from PIL import Image

ASSET_EXT = re.compile(
    r"\.(png|jpe?g|gif|webp|svg|ico|bmp|tiff?|avif|pdf|zip|rar|7z|mp4|mov|avi|mp3|wav|"
    r"css|js|json|xml|rss|woff2?|ttf|otf|eot)(\?.*)?$",
    re.IGNORECASE,
)

# Runs inside the page. Returns the page summary plus raw candidate data.
EXTRACT_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const abs = (u) => { if (!u) return null; try { return new URL(u, document.location.href).href; } catch (e) { return null; } };
  const metaOf = (sel) => { const el = document.querySelector(sel); return el ? clean(el.getAttribute('content') || '') : ''; };

  const page = {
    url: document.location.href,
    title: clean(document.title),
    description: metaOf('meta[name="description"]') || metaOf('meta[property="og:description"]'),
    headings: [...document.querySelectorAll('h1, h2')].slice(0, 12)
      .map((e) => clean(e.innerText)).filter(Boolean),
    text: clean(document.body ? document.body.innerText : '').slice(0, 3000),
  };
  const heroImg = abs(metaOf('meta[property="og:image"]'));

  const images = [];
  const seenImg = new Set();
  for (const img of document.querySelectorAll('img')) {
    const raw = img.currentSrc || img.src;
    if (!raw || raw.startsWith('data:')) continue;
    const rect = img.getBoundingClientRect();
    const w = img.naturalWidth || rect.width;
    const h = img.naturalHeight || rect.height;
    if (w < 140 || h < 140) continue;
    const url = abs(raw);
    if (!url || seenImg.has(url)) continue;
    seenImg.add(url);

    let node = img.parentElement;
    let context = '';
    for (let i = 0; i < 5 && node; i++) {
      const t = clean(node.innerText);
      if (t.length > 8) { context = t; break; }
      node = node.parentElement;
    }
    const anchor = img.closest('a[href]');
    const anchorText = clean(anchor && anchor.innerText);
    const label = clean(img.alt) || anchorText || clean(img.getAttribute('title')) || '';
    images.push({
      url: url,
      alt: label.slice(0, 120),
      context: context.slice(0, 260),
      link: anchor ? abs(anchor.getAttribute('href')) : null,
      width: Math.round(w),
      height: Math.round(h),
    });
    if (images.length >= 60) break;
  }

  const links = [];
  const seenLink = new Set();
  for (const el of document.querySelectorAll('a[href]')) {
    const url = abs(el.getAttribute('href'));
    if (!url || !/^https?:/i.test(url)) continue;
    const text = clean(el.innerText) || clean(el.getAttribute('aria-label')) || clean(el.getAttribute('title'));
    if (text.length < 3 || text.length > 90) continue;
    if (seenLink.has(url)) continue;
    seenLink.add(url);
    let node = el, context = '';
    for (let i = 0; i < 5 && node; i++) {
      node = node.parentElement;
      if (!node) break;
      const t = clean(node.innerText);
      if (t.length >= 10) { context = t.slice(0, 320); break; }
    }
    links.push({
      url: url,
      text: text,
      context: context,
      hasImage: !!el.querySelector('img'),
    });
    if (links.length >= 80) break;
  }

  return { page: page, heroImg: heroImg, images: images, links: links };
}
"""


def settle(page) -> None:
    """Nudge lazy-loaded content into view, then scroll back to the top."""
    page.wait_for_timeout(900)
    for _ in range(3):
        page.mouse.wheel(0, 1200)
        page.wait_for_timeout(350)
    page.mouse.wheel(0, -8000)
    page.wait_for_timeout(300)


def _to_rgb(img: Image.Image) -> Image.Image:
    """Flatten transparency onto the dark UI background instead of warning."""
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (13, 15, 18))
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")


def save_screenshot(page, dest: Path, full_page: bool = False) -> tuple[int, int] | None:
    try:
        png = page.screenshot(full_page=full_page, type="png")
        img = _shrink(_to_rgb(Image.open(io.BytesIO(png))), max_w=900)
        dest.parent.mkdir(parents=True, exist_ok=True)
        img.save(dest, "JPEG", quality=78)
        return img.size
    except Exception:
        return None


def fetch_image(ctx, url: str, dest: Path, max_side: int = 640) -> tuple[int, int] | None:
    """Download an image through the browser context (keeps cookies / referer)."""
    try:
        resp = ctx.request.get(url, timeout=20000)
        if not resp.ok:
            return None
        ctype = (resp.headers or {}).get("content-type", "")
        if ctype and not ctype.startswith("image/"):
            return None
        body = resp.body()
        if len(body) < 1200:
            return None
        img = Image.open(io.BytesIO(body))
        img = _to_rgb(img)
        if img.width < 90 or img.height < 90:
            return None
        img = _shrink(img, max_w=max_side)
        dest.parent.mkdir(parents=True, exist_ok=True)
        img.save(dest, "JPEG", quality=80)
        return img.size
    except Exception:
        return None


def _shrink(img: Image.Image, max_w: int, max_h: int = 2400) -> Image.Image:
    if img.width > max_w:
        ratio = max_w / float(img.width)
        img = img.resize((max_w, max(1, int(img.height * ratio))), Image.LANCZOS)
    if img.height > max_h:
        ratio = max_h / float(img.height)
        img = img.resize((max(1, int(img.width * ratio)), max_h), Image.LANCZOS)
    return img


def is_page_like(url: str) -> bool:
    return not ASSET_EXT.search(url)
