"""Load agent definitions (YAML) and the shared house rules."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

REQUIRED = ("slug", "name", "tagline", "persona", "preferred_artifact", "fallback_replies")   # schema 1
# Schema 2 (Character Engine V2): who the character IS, not how to be funny. persona becomes optional.
REQUIRED_V2 = ("slug", "name", "tagline", "preferred_artifact", "fallback_replies",
               "want", "fear", "core_belief", "blind_spot", "contradiction", "strengths", "weaknesses", "voice", "under_pressure", "when_ignored")
PROFILE_FIELDS = (            # rendered in this order in the character bible
    ("want", "Wants"), ("fear", "Fears"), ("core_belief", "Believes"), ("blind_spot", "Blind spot"),
    ("contradiction", "Contradiction"), ("strengths", "Good at"), ("weaknesses", "Bad at"),
    ("voice", "Voice"), ("under_pressure", "Under pressure"), ("when_ignored", "When ignored"),
)
ARTIFACT_TYPES = ("calendar_invite", "rag_slide", "kpi")
ROLES = ("manager", "technician", "advisor")
DOMAINS = ("it", "corporate", "public", "healthcare", "education", "retail")


@dataclass(frozen=True)
class Agent:
    slug: str
    name: str
    tagline: str
    persona: str
    preferred_artifact: str
    fallback_replies: list[str] = field(default_factory=list)
    role: str = "manager"
    domains: tuple = DOMAINS
    schema_version: int = 1
    profile: tuple = ()            # ((field, text), ...) for schema 2
    relationships: tuple = ()      # ((other_slug, text), ...)

    job_title: str = ""
    authority: str = ""
    authority_limits: str = ""

    def sheet(self, cast: set[str] | None = None) -> str:
        """Who this character is, for the writers. Relationships are limited to `cast` if given."""
        org = [f"Job: {self.job_title}. Mandate: {self.authority}. Limits: {self.authority_limits}"] if self.job_title else []
        if self.schema_version < 2:
            return "\n".join(org + [self.persona.strip()])
        labels = dict(PROFILE_FIELDS)
        out = org + ([self.persona.strip()] if self.persona.strip() else [f"{labels[k]}: {v}" for k, v in self.profile])
        rel = [(o, t) for o, t in self.relationships if cast is None or o in cast]
        if rel:
            out.append("With others: " + "; ".join(f"{o}: {t}" for o, t in rel))
        return "\n".join(out)

    def system_prompt(self, house_rules: str) -> str:
        return (
            f"{house_rules.strip()}\n\n"
            f"## Your persona: {self.name}\n{self.sheet()}\n\n"
            f"Preferred artifact type: {self.preferred_artifact}\n"
        )

    def public(self) -> dict:
        return {"slug": self.slug, "name": self.name, "tagline": self.tagline, "role": self.role,
                "domains": list(self.domains), "job_title": self.job_title, "authority": self.authority, "authority_limits": self.authority_limits}

    def works_in(self, domain: str) -> bool:
        return domain in self.domains


def load_agents(agents_dir: Path) -> tuple[dict[str, Agent], str]:
    house_rules = (agents_dir / "_house_rules.md").read_text(encoding="utf-8")
    agents: dict[str, Agent] = {}
    for path in sorted(agents_dir.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ValueError(f"{path.name}: expected a mapping")
        version = int(data.get("schema_version") or 1)
        if version not in (1, 2):
            raise ValueError(f"{path.name}: unknown schema_version {version}")
        missing = [k for k in (REQUIRED_V2 if version == 2 else REQUIRED) if not data.get(k)]
        if missing:
            raise ValueError(f"{path.name}: missing {', '.join(missing)}")
        if not isinstance(data["fallback_replies"], list) or not all(isinstance(x, str) and x.strip() for x in data["fallback_replies"]):
            raise ValueError(f"{path.name}: fallback_replies must be non-empty strings")
        if data["preferred_artifact"] not in ARTIFACT_TYPES:
            raise ValueError(f"{path.name}: unknown preferred_artifact {data['preferred_artifact']!r}")
        if data["slug"] != path.stem:
            raise ValueError(f"{path.name}: slug must match file name")
        role = data.get("role", "manager")
        if role not in ROLES:
            raise ValueError(f"{path.name}: role must be one of {', '.join(ROLES)}")
        domains = tuple(data.get("domains") or DOMAINS)
        unknown = [d for d in domains if d not in DOMAINS]
        if unknown:
            raise ValueError(f"{path.name}: unknown domains {unknown}")
        profile = []
        for key, _ in PROFILE_FIELDS:
            value = data.get(key)
            if isinstance(value, list):
                value = ", ".join(str(v) for v in value)
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{path.name}: {key} must be text")
            if value and value.strip():
                profile.append((key, " ".join(value.split())))
        rel = data.get("relationships") or {}
        if not isinstance(rel, dict) or not all(isinstance(v, str) for v in rel.values()):
            raise ValueError(f"{path.name}: relationships must map a slug to a sentence")
        org = {k: data.get(k, "") for k in ("job_title", "authority", "authority_limits")}
        if any(org.values()) and not all(isinstance(v, str) and v.strip() for v in org.values()):
            raise ValueError(f"{path.name}: incomplete organisational authority")
        agents[data["slug"]] = Agent(
            **org,
            slug=data["slug"], name=data["name"], tagline=data["tagline"], persona=data.get("persona") or "",
            preferred_artifact=data["preferred_artifact"], fallback_replies=data["fallback_replies"],
            role=role, domains=domains, schema_version=version,
            profile=tuple(profile) if version == 2 else (),
            relationships=tuple((k, " ".join(v.split())) for k, v in rel.items()))
    if not agents:
        raise ValueError(f"no agents found in {agents_dir}")
    for a in agents.values():                       # relationships must point at real characters
        unknown = [o for o, _ in a.relationships if o not in agents and o != "you"]
        if unknown:
            raise ValueError(f"{a.slug}.yaml: relationships with unknown characters {unknown}")
    return agents, house_rules
