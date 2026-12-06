from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from .models import Candidate

STOPWORDS = set(
    """a an the and or but if then than that this these those for with without from into onto
    like want need looking find something things some any very really make made my me our your
    you it its is are was were be been being of on in to at by as so we i he she they them
    about over under more most good great best nice cool site website page app component
    components inspiration examples example using use used can could would should""".split()
)


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9][a-z0-9+#.-]*", text.lower())
    return [w for w in words if len(w) > 2 and w not in STOPWORDS]


class KeywordJudge:
    """No-API fallback: ranks items by keyword overlap with the request."""

    name = "keyword"

    def judge(self, cand: Candidate, want: str) -> tuple[float, str, list[str]]:
        terms = _tokens(want)
        if not terms:
            return 0.0, "Empty request.", []
        hay = " ".join([cand.title, cand.context, cand.kind, cand.url]).lower()
        hits = sorted({t for t in terms if t in hay})
        score = 100.0 * len(hits) / len(terms)

        # Reward phrase matches a little.
        phrase_bonus = 0.0
        for bigram in zip(terms, terms[1:]):
            if f"{bigram[0]} {bigram[1]}" in hay:
                phrase_bonus += 12.0
        score = min(100.0, score + phrase_bonus)

        if hits:
            reason = "Keyword match: " + ", ".join(hits[:8])
        else:
            reason = "No keywords matched."
        return round(score, 1), reason, hits[:8]


class AIJudge:
    """Asks an OpenAI-compatible chat model to score an item, optionally with its image."""

    name = "ai"

    SYSTEM = (
        "You are a meticulous UI/UX design scout. A designer describes what they are hunting for; "
        "you judge how well one web page, component, or visual item matches it. Be strict and "
        "opinionated: reserve 85+ for genuinely strong matches, 60-84 for partial matches, and "
        "below 50 for anything unrelated. Base your judgement on what is actually shown, not on "
        "marketing wording. Respond with JSON only: "
        '{"score": <0-100>, "reason": "<one or two specific sentences>", "tags": ["<short tag>", ...]}'
    )

    def __init__(self, api_key: str, base_url: str, model: str, vision: bool = True) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.vision = vision

    def judge(self, cand: Candidate, want: str) -> tuple[float, str, list[str]]:
        text = (
            f"WHAT THE DESIGNER WANTS:\n{want}\n\n"
            f"ITEM TYPE: {cand.kind}\n"
            f"TITLE: {cand.title or '(none)'}\n"
            f"FOUND ON: {cand.source_page}\n"
            f"CONTEXT: {cand.context[:900] or '(none)'}\n"
        )

        content: list[dict] = [{"type": "text", "text": text}]
        if self.vision and cand.thumb:
            data_url = _data_url(cand.thumb)
            if data_url:
                content.append({"type": "image_url", "image_url": {"url": data_url}})

        payload = {
            "model": self.model,
            "temperature": 0.1,
            "max_tokens": 300,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": self.SYSTEM},
                {"role": "user", "content": content if len(content) > 1 else text},
            ],
        }
        try:
            data = self._post(payload)
        except urllib.error.HTTPError as exc:
            # Some providers/models reject response_format or image parts; retry without them.
            if exc.code in (400, 404, 422):
                payload.pop("response_format", None)
                payload["messages"][1]["content"] = text
                try:
                    data = self._post(payload)
                except Exception as exc2:
                    return 0.0, f"AI error: {exc2}", []
            else:
                return 0.0, f"AI error: HTTP {exc.code}", []
        except Exception as exc:
            return 0.0, f"AI error: {exc}", []

        return _parse_verdict(data)

    def _post(self, payload: dict) -> dict:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        last: Exception | None = None
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                last = exc
                if exc.code in (429, 500, 502, 503, 504):
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
            except Exception as exc:  # network hiccup
                last = exc
                time.sleep(1.2 * (attempt + 1))
        raise last or RuntimeError("request failed")


def _data_url(path: str) -> str | None:
    p = Path(path)
    if not p.is_file():
        return None
    raw = p.read_bytes()
    if len(raw) > 2_500_000:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")


def _parse_verdict(data: dict) -> tuple[float, str, list[str]]:
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return 0.0, "AI returned an unexpected response.", []

    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return 0.0, text[:200] or "AI returned no verdict.", []
    try:
        obj = json.loads(match.group(0))
    except json.JSONDecodeError:
        return 0.0, text[:200], []

    try:
        score = float(obj.get("score", 0))
    except (TypeError, ValueError):
        score = 0.0
    score = max(0.0, min(100.0, score))
    reason = str(obj.get("reason", "")).strip()[:400]
    tags = [str(t)[:40] for t in obj.get("tags", []) if t][:8]
    return round(score, 1), reason, tags


def make_judge(no_ai: bool, api_key: str | None, base_url: str, model: str, vision: bool):
    if no_ai:
        return KeywordJudge()
    key = api_key or os.environ.get("TRAWL_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        print(
            "! No API key found, so AI scoring is off. Results will use keyword matching.\n"
            "  Add TRAWL_API_KEY to .env (see .env.example) for real relevance + vision scoring."
        )
        return KeywordJudge()
    return AIJudge(key, base_url, model, vision)
