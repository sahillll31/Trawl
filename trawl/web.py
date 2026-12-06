from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .crawler import Scout
from .env import load_dotenv
from .models import CrawlConfig
from .report import export_all
from .score import make_judge

BASE = Path(__file__).resolve().parent
WEBAPP = BASE / "webapp"
_LOCK = threading.RLock()


class JobRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=8)
    want: str = Field(min_length=3, max_length=4000)
    max_pages: int = Field(20, ge=1, le=100)
    depth: int = Field(1, ge=0, le=3)
    max_items: int = Field(120, ge=5, le=400)
    min_score: float = Field(60, ge=0, le=100)
    vision: bool = True
    no_ai: bool = False


@dataclass
class Job:
    id: str
    want: str
    urls: list[str]
    min_score: float
    no_ai: bool
    vision: bool
    max_pages: int = 20
    depth: int = 1
    max_items: int = 120
    status: str = "queued"
    log: list[str] = field(default_factory=list)
    scored: int = 0
    matches: int = 0
    created: float = field(default_factory=time.time)
    finished: float | None = None
    error: str | None = None
    out_dir: Path | None = None
    judge_name: str = ""

    def note(self, msg: str) -> None:
        with _LOCK:
            self.log.append(str(msg)[:400])
            if len(self.log) > 400:
                del self.log[:-400]

    def public(self) -> dict:
        with _LOCK:
            log = list(self.log)
        return {
            "id": self.id,
            "want": self.want,
            "urls": self.urls,
            "status": self.status,
            "log": log,
            "scored": self.scored,
            "matches": self.matches,
            "min_score": self.min_score,
            "vision": self.vision,
            "created": self.created,
            "finished": self.finished,
            "error": self.error,
            "judge": self.judge_name,
            "report_url": f"/runs/{self.id}/report.html" if self.status == "done" else None,
            "results_url": f"/api/jobs/{self.id}/results" if self.status == "done" else None,
        }


class Jobs:
    def __init__(self, runs: Path) -> None:
        self.runs = runs
        self.runs.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, Job] = {}
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="trawl-job")
        self._restore()

    def _restore(self) -> None:
        metas = sorted(
            self.runs.glob("*/job.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )[:15]
        for meta in metas:
            try:
                data = json.loads(meta.read_text(encoding="utf-8"))
                job = Job(
                    id=data["id"],
                    want=data.get("want", ""),
                    urls=data.get("urls", []),
                    min_score=float(data.get("min_score", 60)),
                    no_ai=bool(data.get("no_ai", True)),
                    vision=bool(data.get("vision", True)),
                    max_pages=int(data.get("max_pages", 20)),
                    depth=int(data.get("depth", 1)),
                    max_items=int(data.get("max_items", 120)),
                )
                job.status = "done"
                job.scored = int(data.get("scored", 0))
                job.matches = int(data.get("matches", 0))
                job.created = float(data.get("created", meta.stat().st_mtime))
                job.finished = data.get("finished")
                job.judge_name = data.get("judge", "")
                job.out_dir = meta.parent
                self._jobs[job.id] = job
            except Exception:
                continue

    def get(self, jid: str) -> Job:
        job = self._jobs.get(jid)
        if not job:
            raise HTTPException(404, "No such run")
        return job

    def recent(self) -> list[dict]:
        jobs = sorted(self._jobs.values(), key=lambda j: j.created, reverse=True)[:15]
        return [j.public() for j in jobs]

    def create(self, req: JobRequest) -> Job:
        slug = re.sub(r"[^a-z0-9]+", "-", req.want.lower()).strip("-")[:24] or "hunt"
        jid = f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}-{uuid.uuid4().hex[:4]}"
        job = Job(
            id=jid,
            want=req.want,
            urls=req.urls,
            min_score=req.min_score,
            no_ai=req.no_ai,
            vision=req.vision,
            max_pages=req.max_pages,
            depth=req.depth,
            max_items=req.max_items,
        )
        job.out_dir = self.runs / jid
        job.out_dir.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            self._jobs[jid] = job
        self._pool.submit(self._run, job)
        return job

    def _run(self, job: Job) -> None:
        job.status = "running"
        try:
            cfg = CrawlConfig(
                seeds=job.urls,
                want=job.want,
                max_pages=job.max_pages,
                depth=job.depth,
                max_items=job.max_items,
                min_score=job.min_score,
                vision=job.vision,
                out_dir=str(job.out_dir),
            )
            judge = make_judge(
                job.no_ai,
                None,
                os.environ.get("TRAWL_BASE_URL", "https://api.openai.com/v1"),
                os.environ.get("TRAWL_MODEL", "gpt-4o-mini"),
                job.vision,
            )
            job.judge_name = judge.name
            job.note(f"judge: {judge.name}")
            candidates = Scout(cfg, judge, log=job.note).run()
            # The web UI filters with a live slider, so keep the static report complete.
            export_all(str(job.out_dir), candidates, replace(cfg, min_score=0))
            job.scored = len(candidates)
            job.matches = sum(1 for c in candidates if c.score >= job.min_score)
            job.status = "done"
            job.note(f"done · {job.scored} items scored")
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            job.status = "error"
            job.error = f"{type(exc).__name__}: {exc}"
            job.note(f"error: {job.error}")
        finally:
            job.finished = time.time()
            self._save(job)

    def _save(self, job: Job) -> None:
        if not job.out_dir:
            return
        payload = {
            "id": job.id,
            "want": job.want,
            "urls": job.urls,
            "status": job.status,
            "scored": job.scored,
            "matches": job.matches,
            "min_score": job.min_score,
            "vision": job.vision,
            "no_ai": job.no_ai,
            "max_pages": job.max_pages,
            "depth": job.depth,
            "max_items": job.max_items,
            "created": job.created,
            "finished": job.finished,
            "judge": job.judge_name,
            "error": job.error,
        }
        try:
            (job.out_dir / "job.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception:
            pass

    def results(self, job: Job) -> list[dict]:
        if not job.out_dir:
            raise HTTPException(404, "No results")
        path = job.out_dir / "results.json"
        if not path.is_file():
            raise HTTPException(409, "This run has no results yet")
        data = json.loads(path.read_text(encoding="utf-8"))
        items = []
        for item in data.get("items", []):
            thumb = item.pop("thumb", None)
            if thumb:
                item["thumb_url"] = f"/thumb/{job.id}/{os.path.basename(thumb)}"
            items.append(item)
        items.sort(key=lambda i: float(i.get("score", 0)), reverse=True)
        return items


def ai_ready() -> bool:
    return bool(os.environ.get("TRAWL_API_KEY") or os.environ.get("OPENAI_API_KEY"))


def create_app(runs_dir: str | Path | None = None) -> FastAPI:
    load_dotenv(Path.cwd() / ".env")
    load_dotenv(BASE.parent / ".env")

    runs = Path(runs_dir or os.environ.get("TRAWL_RUNS", "runs")).resolve()
    jobs = Jobs(runs)

    app = FastAPI(title="trawl", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.mount("/static", StaticFiles(directory=str(WEBAPP)), name="static")
    app.mount("/runs", StaticFiles(directory=str(runs)), name="runs")

    password = os.environ.get("TRAWL_PASSWORD", "")
    username = os.environ.get("TRAWL_USER", "trawl")

    @app.middleware("http")
    async def basic_auth(request, call_next):
        if not password:
            return await call_next(request)
        header = request.headers.get("authorization", "")
        if header.startswith("Basic "):
            try:
                decoded = base64.b64decode(header[6:]).decode("utf-8")
                user, _, pw = decoded.partition(":")
                if secrets.compare_digest(user, username) and secrets.compare_digest(pw, password):
                    return await call_next(request)
            except Exception:
                pass
        return Response(
            "Authentication required",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="trawl"'},
        )

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(WEBAPP / "index.html")

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/api/config")
    def config() -> dict:
        return {
            "ai": ai_ready(),
            "model": os.environ.get("TRAWL_MODEL", "gpt-4o-mini"),
            "vision": os.environ.get("TRAWL_VISION", "1") != "0",
            "protected": bool(password),
        }

    @app.get("/api/jobs")
    def list_jobs() -> dict:
        return {"jobs": jobs.recent()}

    @app.post("/api/jobs")
    def start_job(req: JobRequest) -> dict:
        clean = []
        for raw in req.urls:
            raw = raw.strip()
            if not raw:
                continue
            clean.append(raw if raw.startswith(("http://", "https://")) else "https://" + raw)
        if not clean:
            raise HTTPException(400, "Give at least one URL")
        req.urls = clean[:8]
        job = jobs.create(req)
        return {"id": job.id}

    @app.get("/api/jobs/{jid}")
    def get_job(jid: str) -> dict:
        return jobs.get(jid).public()

    @app.get("/api/jobs/{jid}/results")
    def get_results(jid: str) -> dict:
        job = jobs.get(jid)
        return {"job": job.public(), "items": jobs.results(job)}

    @app.get("/thumb/{jid}/{name}")
    def thumb(jid: str, name: str) -> FileResponse:
        job = jobs.get(jid)
        if not job.out_dir:
            raise HTTPException(404, "No run")
        safe = os.path.basename(name)
        path = job.out_dir / "thumbs" / safe
        if not path.is_file():
            raise HTTPException(404, "No thumbnail")
        return FileResponse(path, media_type="image/jpeg")

    return app


def serve(argv: list[str] | None = None) -> int:
    load_dotenv(Path.cwd() / ".env")
    load_dotenv(BASE.parent / ".env")

    parser = argparse.ArgumentParser(prog="trawl web", description="Run the trawl web app.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--runs", default=os.environ.get("TRAWL_RUNS", "runs"))
    parser.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    args = parser.parse_args(argv)

    app = create_app(args.runs)
    shown = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{shown}:{args.port}"
    print(f"\n  trawl web · {url}")
    print(f"  judge     · {'ai' if ai_ready() else 'keyword (set TRAWL_API_KEY for vision scoring)'}")
    print()
    if not args.no_browser:
        threading.Timer(1.6, lambda: webbrowser.open(url)).start()

    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


app = create_app()
