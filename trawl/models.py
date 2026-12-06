from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Candidate:
    """One thing we may want to show the user: a page, an image, or a link."""

    kind: str  # "page" | "image" | "link"
    url: str
    title: str = ""
    context: str = ""
    image_url: str | None = None
    thumb: str | None = None  # relative path inside the output dir
    source_page: str = ""
    score: float = 0.0
    reason: str = ""
    tags: list[str] = field(default_factory=list)

    def key(self) -> str:
        return f"{self.kind}|{self.url}|{self.image_url or ''}"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CrawlConfig:
    seeds: list[str]
    want: str
    max_pages: int = 30
    depth: int = 1
    max_items: int = 120
    min_score: float = 60.0
    images: bool = True
    vision: bool = True
    allow_external: bool = False
    ignore_robots: bool = False
    delay: float = 0.6
    timeout: int = 30
    workers: int = 4
    headful: bool = False
    full_page: bool = False
    out_dir: str = "out"
