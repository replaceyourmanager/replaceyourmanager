"""Parse and sanitise the model's JSON answer; build fallback artifacts."""
from __future__ import annotations

import json
import random
import re

MAX_REPLY = 600
MAX_FIELD = 120


def extract_json(text: str, must_have: str | None = None) -> dict | None:
    """Find the JSON object in a model answer: tolerates ```json fences, prose before or after,
    and stray braces. Returns the first object (containing `must_have`, if given)."""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text)
    decoder = json.JSONDecoder()
    for start in [m.start() for m in re.finditer(r"\{", cleaned)][:50]:
        try:
            obj, _ = decoder.raw_decode(cleaned, start)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and (must_have is None or must_have in obj):
            return obj
    return None


def _clip(value, limit=MAX_FIELD) -> str:
    return str(value).strip()[:limit]


def fallback_artifact(kind: str, problem: str, rng: random.Random) -> dict:
    topic = _clip(problem, 60).rstrip(" .!?:;,") or "Everything"
    if kind == "reorg":
        return {
            "type": "reorg",
            "new_team": "Center of Excellence for Problem Ownership",
            "new_title": "Senior Owner of Everything",
            "effective": "Monday",
        }
    if kind == "rag_slide":
        return {
            "type": "rag_slide",
            "title": f"{topic}: executive summary",
            "status": "amber",
            "bullets": ["Risk: identified", "Impact: being assessed", "Next step: more visibility"],
        }
    if kind == "kpi":
        return {
            "type": "kpi",
            "name": "Problem Awareness Index",
            "value": f"{rng.randint(150, 450)}%",
            "trend": "up",
        }
    return {
        "type": "calendar_invite",
        "title": f"Sync: {topic}",
        "duration_min": rng.choice([30, 45, 60, 90]),
        "recurrence": "weekly",
        "agenda": "TBD",
    }


def _sanitise_artifact(raw: dict | None, preferred: str, problem: str, rng: random.Random) -> dict:
    if not isinstance(raw, dict):
        return fallback_artifact(preferred, problem, rng)
    kind = raw.get("type")
    if kind == "calendar_invite":
        try:
            duration = max(5, min(int(raw.get("duration_min", 60)), 480))
        except (TypeError, ValueError):
            duration = 60
        recurrence = raw.get("recurrence") if raw.get("recurrence") in ("none", "daily", "weekly") else "weekly"
        return {
            "type": kind,
            "title": _clip(raw.get("title") or "Sync"),
            "duration_min": duration,
            "recurrence": recurrence,
            "agenda": _clip(raw.get("agenda") or "TBD"),
        }
    if kind == "rag_slide":
        bullets = raw.get("bullets") if isinstance(raw.get("bullets"), list) else []
        status = raw.get("status") if raw.get("status") in ("red", "amber", "green") else "amber"
        return {
            "type": kind,
            "title": _clip(raw.get("title") or "Executive summary"),
            "status": status,
            "bullets": [_clip(b) for b in bullets[:5]] or ["More visibility needed"],
        }
    if kind == "reorg":
        return {
            "type": kind,
            "new_team": _clip(raw.get("new_team") or "Center of Excellence for Problem Ownership"),
            "new_title": _clip(raw.get("new_title") or "Senior Owner of Everything"),
            "effective": _clip(raw.get("effective") or "Monday", 40),
        }
    if kind == "kpi":
        trend = raw.get("trend") if raw.get("trend") in ("up", "down", "sideways") else "up"
        return {
            "type": kind,
            "name": _clip(raw.get("name") or "Synergy Index"),
            "value": _clip(raw.get("value") or "312%", 30),
            "trend": trend,
        }
    return fallback_artifact(preferred, problem, rng)


def parse_model_output(text: str, preferred: str, problem: str, rng: random.Random) -> dict | None:
    """Return {"reply", "artifact"} or None when the output is unusable."""
    data = extract_json(text, "reply")
    reply = data.get("reply") if isinstance(data, dict) else None
    if not isinstance(reply, str) or not reply.strip():
        return None
    return {
        "reply": reply.strip()[:MAX_REPLY],
        "artifact": _sanitise_artifact(data.get("artifact"), preferred, problem, rng),
    }
