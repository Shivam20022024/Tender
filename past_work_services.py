"""Past-work service types: the kinds of service a company has delivered, derived from its completed projects.

Each project (title + scope) is embedded with the sentence-transformers model the matcher already uses; projects that are
close in meaning are grouped, and each group is labelled by its most representative project. Nothing is predefined, so the
labels come from the company's own projects. The result is stored in the profile (company_profile_v1.company.experience.service_types)
every time the profile is saved, and scope matching then treats the labels as additional company capabilities.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
GROUP_SIMILARITY = 0.38  # project texts (title + scope) at least this close in meaning (cosine) to a group's centre join it; related projects score about 0.4-0.6, unrelated ones below 0.32
MAX_TYPES = 12
LABEL_CHARS = 80


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


@lru_cache(maxsize=1)
def _model():
    try:
        from sentence_transformers import SentenceTransformer
        return SentenceTransformer(MODEL_NAME)
    except Exception:  # package or model not available: each distinct project becomes its own service type
        return None


def _label(row: dict[str, str]) -> str:
    text = row["title"] or row["scope"]
    if len(text) <= LABEL_CHARS:
        return text
    return text[:LABEL_CHARS].rsplit(" ", 1)[0].rstrip(" ,;:-") or text[:LABEL_CHARS]


def service_types(projects: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """[{label, project_count, projects, basis}] for completed projects (an empty list when there are none)."""
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for project in projects or []:
        if not isinstance(project, dict):
            continue
        title, scope = _clean(project.get("title")), _clean(project.get("scope"))
        text = f"{title}. {scope[:300]}" if title and scope else (title or scope[:300])
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        rows.append({"title": title, "scope": scope, "text": text})
    if not rows:
        return []

    groups: list[list[int]] = [[i] for i in range(len(rows))]
    model = _model() if len(rows) > 1 else None
    if model is not None:
        import numpy as np
        emb = model.encode([r["text"] for r in rows], normalize_embeddings=True)
        groups, sums = [], []
        for i in range(len(rows)):
            best, best_sim = None, -1.0
            for g, total in enumerate(sums):
                sim = float(np.dot(emb[i], total) / (np.linalg.norm(total) or 1.0))
                if sim > best_sim:
                    best, best_sim = g, sim
            if best is not None and best_sim >= GROUP_SIMILARITY:
                groups[best].append(i)
                sums[best] = sums[best] + emb[i]
            else:
                groups.append([i])
                sums.append(emb[i].copy())
        centre = [total / (np.linalg.norm(total) or 1.0) for total in sums]
        groups = [sorted(members, key=lambda i: -float(np.dot(emb[i], centre[g])))for g, members in enumerate(groups)]  # most representative first

    types = [{"label": _label(rows[members[0]]), "project_count": len(members),
              "projects": [_label(rows[i]) for i in members[:5]], "basis": "semantic grouping of completed projects"} for members in groups]
    types.sort(key=lambda t: (-t["project_count"], t["label"].casefold()))
    return types[:MAX_TYPES]
