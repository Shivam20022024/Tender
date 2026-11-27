"""Match Bihar tenders with TenderCrawl's existing matcher and company profile.

This is only an adapter, like gail_matcher.py: it maps the Bihar crawler's View output (read-only, in the Bihar
folder) into the inputs of ``eligibility_matcher.score_tender`` and calls that function. No scoring or checking
logic lives here. The keyword filter has already been applied by the portal when the listing was collected.

Run with TenderCrawl's Python, cwd = TenderCrawl:   python bihar_matcher.py
Writes bihar_eligibility_results.json (same format as eligibility_results.json).
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import eligibility_matcher as em

ROOT = em.ROOT
CONFIG_FILE = ROOT / "bihar_config.json"
OUTPUT_FILE = ROOT / "bihar_eligibility_results.json"
VIEW_FILE = "bihar_tender_view_results.json"
BIHAR_LISTING_URL = "https://eproc2.bihar.gov.in/EPSV2Web/openarea/tenderListingPage.action"
IST = timezone(timedelta(hours=5, minutes=30))
MAX_TEXT_CHARS = 80000
SOURCE = "bihar_view"


def bihar_root() -> Path | None:
    env = os.environ.get("TENDERCRAWL_BIHAR_ROOT")
    if env:
        return Path(env)
    cfg = em.load_json(CONFIG_FILE, {})
    value = cfg.get("bihar_root") if isinstance(cfg, dict) else None
    return Path(value) if value else None


def local_iso(value: Any) -> str | None:
    """'2026-11-27T09:30:00+00:00' -> '2026-11-27T15:00:00' (Bihar times are IST; the matcher compares local times)."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(IST).replace(tzinfo=None)
    return moment.isoformat(timespec="seconds")


def listing_date(value: Any) -> str | None:
    iso = local_iso(value)
    return datetime.fromisoformat(iso).strftime("%d-%m-%Y %I:%M %p") if iso else None


def _param(label: str, value: Any, raw: Any, source: str = SOURCE) -> dict[str, Any]:
    return {"label": label, "value": value, "raw": str(raw), "source": source}


def _amount(value: Any) -> float | None:
    text = re.sub(r"[^0-9.]", "", str(value or ""))
    try:
        return float(text) if text else None
    except ValueError:
        return None


def _readable(label: str, value: Any) -> str:
    """Epoch-millisecond values in date fields become readable IST dates; everything else is shown as written."""
    text = str(value).strip()
    if "date" in label.casefold() and re.fullmatch(r"\d{13}", text):
        moment = datetime.fromtimestamp(int(text) / 1000, tz=timezone.utc).astimezone(IST)
        return moment.strftime("%d-%m-%Y %I:%M %p IST")
    return text


def view_text(rec: dict[str, Any]) -> str:
    """The tender's View data as plain text: the same facts the portal shows, one 'label: value' per line."""
    view = rec.get("view_details") or {}
    work = view.get("work_details") or {}
    organisation = view.get("organisation") or {}
    lines = [
        f"Tender: {rec.get('subject') or ''}",
        f"Reference no: {rec.get('reference_no') or ''}",
        f"Department: {organisation.get('department_name') or ''}",
        f"Organisation: {organisation.get('organisation_name') or ''}",
        f"Description: {work.get('description') or rec.get('description') or ''}",
    ]
    if work.get("nit_or_scope_text"):
        lines.append(f"Notice / scope of work: {work['nit_or_scope_text']}")
    if work.get("work_location"):
        lines.append(f"Work location: {work['work_location']}")
    if rec.get("estimated_value_inr") is not None and rec.get("estimated_value_visibility") in (None, "Y"):
        lines.append(f"Estimated value (INR): {rec['estimated_value_inr']}")
    for name, fields in (rec.get("template_fields") or {}).items():
        if not isinstance(fields, dict) or name.startswith("Attachments"):
            continue
        body = [f"{label}: {_readable(label, value)}" for label, value in fields.items() if value not in (None, "")]
        if body:
            lines.append("")
            lines.append(re.sub(r"\s+#\d+$", "", name).upper())
            lines.extend(body)
    return "\n".join(lines)[:MAX_TEXT_CHARS].strip()


def _payments(rec: dict[str, Any]) -> list[dict[str, Any]]:
    view = rec.get("view_details") or {}
    return [p for p in ((view.get("financial_details") or {}).get("payments") or []) if isinstance(p, dict)]


def attachment_names(rec: dict[str, Any]) -> list[dict[str, str]]:
    """File names the portal lists for the tender (the crawler does not download them)."""
    names: list[dict[str, str]] = []
    for name, fields in (rec.get("template_fields") or {}).items():
        if not isinstance(fields, dict) or not name.startswith("Attachments"):
            continue
        label = str(fields.get("File Name") or fields.get("Label") or "").strip()
        raw = str(fields.get("Attach File") or "")
        filename = raw.split("|")[-1].strip() if "|" in raw else label
        if filename or label:
            names.append({"label": label or filename, "filename": filename})
    return names


def build_inputs(rec: dict[str, Any]) -> dict[str, Any]:
    """Map one Bihar View record to the arguments of eligibility_matcher.score_tender."""
    view = rec.get("view_details") or {}
    organisation = view.get("organisation") or {}
    dates = view.get("important_dates") or {}
    bid_id = str(rec.get("bid_id") or f"BIHAR:{rec.get('tender_id')}")
    department = organisation.get("department_name") or organisation.get("organisation_name") or ""
    tender = {
        "bid_id": bid_id,
        "item_description": rec.get("subject") or rec.get("description"),
        "department": "Bihar eProcurement — " + str(department) if department else "Bihar eProcurement",
        "bid_url": rec.get("detail_url") or BIHAR_LISTING_URL,
        "quantity": None,
        "start_date": listing_date(rec.get("bid_start_at")),
        "end_date": listing_date(rec.get("submission_deadline")),
    }
    text = view_text(rec)
    pdf_status = {"status": "text_extracted_bihar_view" if text else "no_view_data", "filename": None, "pages": None}

    params: dict[str, Any] = {}
    emd = next((p for p in _payments(rec) if re.search(r"\bemd\b|earnest", str(p.get("payment_type") or ""), re.I)), None)
    amount = _amount(emd.get("amount")) if emd else None
    if amount is not None:  # no EMD entry in the View means "not stated", never "not required"
        params["emd_amount"] = _param("EMD amount", amount, emd.get("amount"))
        params["emd_required"] = _param("EMD required", amount > 0, emd.get("amount"))
    estimate = rec.get("estimated_value_inr")
    if isinstance(estimate, (int, float)) and rec.get("estimated_value_visibility") in (None, "Y"):
        params["estimated_bid_value"] = _param("Estimated bid value", float(estimate), estimate)
    for key, label, field in (("bid_end_datetime", "Bid end date/time", "submission_deadline"),
                              ("bid_opening_datetime", "Bid opening date/time", "bid_open_at")):
        iso = local_iso(rec.get(field))
        if iso:
            params[key] = _param(label, iso, rec.get(field))
    return {"tender": tender, "pdf_text": text, "pdf_status": pdf_status, "bid_parameters": params, "reference": rec.get("reference_no")}


def bihar_extras(rec: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    organisation = (rec.get("view_details") or {}).get("organisation") or {}
    return {
        "source": "bihar", "bihar_tender_id": str(rec.get("tender_id") or ""), "bihar_reference_no": inputs["reference"] or None,
        "bihar_department": organisation.get("department_name"), "bihar_organisation": organisation.get("organisation_name"),
        "bihar_matched_keywords": [str(k) for k in rec.get("matched_keywords") or []],
        "bihar_attachments": attachment_names(rec), "bihar_payments": _payments(rec),
        "bihar_published_at": local_iso(rec.get("published_at")), "bihar_submission_deadline": local_iso(rec.get("submission_deadline")),
    }


def main() -> None:
    profile = em.load_json(em.PROFILE_FILE, {})
    if not isinstance(profile, dict) or not profile.get("company_name"):
        raise SystemExit("Company profile missing. Save Company Profile in the dashboard first.")
    root = bihar_root()
    if root is None or not (root / VIEW_FILE).exists():
        raise SystemExit("Bihar output not found. Check bihar_config.json and run the Bihar crawler first.")
    terms = em.profile_terms(em.profile_corpus(profile))
    if not terms:
        raise SystemExit("Company profile has too little capability information to compare. Add description, sectors, and capabilities first.")
    data = em.load_json(root / VIEW_FILE, {})
    records = [t for t in (data.get("tenders") or []) if isinstance(t, dict)] if isinstance(data, dict) else []
    if not records:
        print("No Bihar tender records: the crawler found no tenders for the configured keywords. Writing an empty report.")

    results = []
    for rec in records:
        inputs = build_inputs(rec)
        row = em.score_tender(
            inputs["tender"], inputs["pdf_text"], inputs["pdf_status"], profile, terms,
            corrigendum_text="", bid_parameters=inputs["bid_parameters"], corrigendum_entries=[],
        )
        row.update(bihar_extras(rec, inputs))
        results.append(row)
    results.sort(key=lambda row: row["suitability_score"], reverse=True)

    report = {
        "company_name": profile.get("company_name"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "Bihar tenders screened with the same matcher as GeM and GAIL, using the tender data the Bihar portal's View page shows "
                  "(payments, required documents, terms, BOQ). Tender PDFs are not downloaded. Human verification remains required.",
        "profile_terms_compared": len(terms),
        "tenders_evaluated": len(results),
        "pdfs_with_extractable_text": sum(1 for row in results if row.get("pdf_text_status") == "text_extracted_bihar_view"),
        "tenders_with_corrigendum": sum(bool(row["corrigendum"]["available"]) for row in results),
        "tenders_with_bid_parameters": sum(bool(row["bid_parameters"]) for row in results),
        "bihar_keywords": data.get("keywords") or [],
        **em.prequalification_summary(results),
        "source": "bihar",
        "bihar_root": str(root),
        "results": results,
    }
    temp = OUTPUT_FILE.with_suffix(OUTPUT_FILE.suffix + ".tmp")
    temp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(OUTPUT_FILE)
    print(f"Company: {report['company_name']}")
    print(f"Bihar tenders evaluated: {len(results)}")
    print(f"Tenders with View text: {report['pdfs_with_extractable_text']}")
    print(f"Report saved: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
