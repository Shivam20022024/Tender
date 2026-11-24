"""A deterministic stand-in for the OpenAI client (no network, no cost) plus helpers for the check scripts.

Used by scripts/check_criteria_fixtures.py, scripts/check_gail_matcher.py and tests/test_engine_fallback.py so that nothing in the repo's checks
can make a paid call unless a script is started with --live and the estimate is confirmed with "yes".
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import types
from pathlib import Path

CHARS_PER_TOKEN = 4.0
CALL_OVERHEAD_TOKENS = 4000      # system prompt + redacted profile + parameters, as in compare_matching_engines.py
OUTPUT_TOKENS_PER_CALL = 1800


def pin_engine(em, engine: str, **overrides) -> Path:
    """Use ``engine`` ('legacy' or 'openai') for this process through a temporary copy of the policy file (outside the repo).
    ``overrides`` set other policy keys in that copy, for example startup_reject_without_exemption=True."""
    policy = em.load_json(em.MATCHING_POLICY_FILE, {})
    policy = dict(policy) if isinstance(policy, dict) else {}
    policy["matching_engine"] = engine
    policy.update(overrides)
    path = Path(tempfile.mkdtemp(prefix="tendercrawl_policy_")) / "matching_policy.json"
    path.write_text(json.dumps(policy), encoding="utf-8")
    em.MATCHING_POLICY_FILE = path
    return path


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        line = " ".join(line.split())
        if len(line) >= 30 and "--- PAGE" not in line:
            return line[:90]
    return ""


def install_mock(om, fail_for: tuple = ()) -> dict:
    """Replace the OpenAI client of the openai_matcher module ``om`` with a deterministic fake. Returns a state dict:
    {'calls': n, 'texts': {bid_id: [bid text, corrigendum text, other text]}}. Tenders whose id contains a string in ``fail_for`` get an API error."""
    state: dict = {"calls": 0, "texts": {}}
    original_match = om.match_tender

    def spy(**kw):
        state["texts"][str((kw.get("tender") or {}).get("bid_id"))] = [kw.get("pdf_text") or "", kw.get("corrigendum_text") or "", om._extras_text(kw.get("extra_texts"))]
        return original_match(**kw)

    def handler(kwargs):
        user = json.loads(kwargs["input"][1]["content"])
        if kwargs["text_format"] is om.Extraction:
            quote = _first_line(user.get("text"))
            return om.Extraction(conditions=[om.Condition(topic="eligibility", text="a condition", quote=quote, page=None, source="bid_text")] if quote else [])
        bid = str(user["tender_listing"].get("bid_id"))
        if any(token in bid for token in fail_for):
            raise ValueError("mock API failure")
        document = user.get("document") or {}
        conditions = user.get("extracted_conditions") or []
        quote = _first_line(document.get("bid_text")) or (conditions[0]["quote"] if conditions else "") or str(user["tender_listing"].get("item_description") or "")[:90]
        rows = [om.Row(category="scope_match", clause="Scope", quote=quote, source="bid_text", status="Potentially meets", reason="mock: scope covered", criterion_tier="potential"),
                om.Row(category="mandatory_compliance", clause="Declarations", quote=quote, source="bid_text", status="Needs verification", reason="mock: declarations to prepare", criterion_tier="mandatory")]
        return om.MatchOutput(rows=rows, fit_score=55.0, matched_capabilities=["mock"], summary="mock answer")

    class Client:
        def __init__(self):
            self.responses = types.SimpleNamespace(parse=self.parse)
            self.models = types.SimpleNamespace(retrieve=lambda model: types.SimpleNamespace(id=model))

        def parse(self, **kwargs):
            state["calls"] += 1
            return types.SimpleNamespace(output_parsed=handler(kwargs), status="completed", model=kwargs["model"], usage=types.SimpleNamespace(input_tokens=1000, output_tokens=200))

    om.CACHE_DIR = Path(tempfile.mkdtemp(prefix="tendercrawl_mock_cache_"))
    om.has_api_key = lambda: True
    om._make_client = lambda: Client()
    om._sleep = lambda seconds: None
    om.match_tender = spy
    om._PROBE.update(at=0.0, ok=None, reason="")
    return state


def estimate(state: dict, chunk_chars: int = 48000) -> dict:
    """Calls and tokens a real run would use, from the texts the mock run saw (chars / 4, 12,000-token chunks)."""
    calls = tokens_in = 0
    for texts in state["texts"].values():
        chars = sum(len(t) for t in texts)
        chunks = 0 if chars <= chunk_chars else sum(max(1, -(-len(t) // chunk_chars)) for t in texts if t)
        calls += chunks + 1
        tokens_in += int(chars / CHARS_PER_TOKEN) + CALL_OVERHEAD_TOKENS * (chunks + 1)
    return {"tenders": len(state["texts"]), "calls": calls, "input_tokens": tokens_in, "output_tokens": calls * OUTPUT_TOKENS_PER_CALL}


def confirm_live(est: dict) -> bool:
    """Print the estimate (cost only when TENDERCRAWL_PRICE_IN / TENDERCRAWL_PRICE_OUT per 1M tokens are set) and ask for 'yes'."""
    price_in, price_out = os.environ.get("TENDERCRAWL_PRICE_IN"), os.environ.get("TENDERCRAWL_PRICE_OUT")
    cost = (f"about {est['input_tokens'] / 1e6 * float(price_in) + est['output_tokens'] / 1e6 * float(price_out):.2f} (in your price unit)" if price_in and price_out
            else "not computed (set TENDERCRAWL_PRICE_IN and TENDERCRAWL_PRICE_OUT, per 1M tokens, to see it)")
    print(f"LIVE run estimate: {est['tenders']} tender(s) reach OpenAI, about {est['calls']} calls, ~{est['input_tokens']:,} input and ~{est['output_tokens']:,} output tokens; cost {cost}.")
    if est["calls"] == 0:
        return True
    if not sys.stdin.isatty():
        print("No terminal to confirm on: nothing was sent to OpenAI.")
        return False
    return input('Type "yes" to call OpenAI: ').strip().lower() == "yes"
