from __future__ import annotations

import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / "bin" / "python"
CRAWLER = ROOT / "tender_scrapper.py"
PDF_SCRIPT = ROOT / "pdf_scrapper.py"
MATCHER_SCRIPT = ROOT / "eligibility_matcher.py"
MATCH_RESULTS = ROOT / "eligibility_results.json"
TENDERS = ROOT / "tender_results.json"
PDF_RESULTS = ROOT / "pdf_results.json"
CONFIG = ROOT / "scheduler_config.json"
COMPANY_PROFILE = ROOT / "company_profile.json"
LOGS = ROOT / "dashboard_logs"
LOGS.mkdir(exist_ok=True)

st.set_page_config(page_title="Tender Intelligence", page_icon="📋", layout="wide")
st.markdown(
    """<style>
    .stApp{background:#f5f7fb}
    .hero{padding:26px 30px;border-radius:18px;background:linear-gradient(120deg,#132238,#1d4567,#256b73);color:white;margin-bottom:20px}
    .hero h1{margin:0}.hero p{margin:8px 0 0;color:#dbeafe}
    .metric{background:white;border:1px solid #e5eaf1;border-radius:14px;padding:18px;min-height:105px}
    .metric small{color:#667085}.metric h2{margin:8px 0;color:#101828}
    .block-container{padding-top:1.5rem}
    </style>""",
    unsafe_allow_html=True,
)

# Each sector is a configurable schema. "text", "number", "textarea",
# "multiselect", and "yesno" are rendered by the same profile-form engine.
SECTOR_FIELDS: dict[str, list[dict[str, Any]]] = {
    "IT services": [
        {"key": "it_service_lines", "label": "IT service lines offered", "type": "multiselect", "options": [
            "Software development", "Web development", "Mobile applications", "Cloud services",
            "Cybersecurity", "Networking and infrastructure", "AI / Machine Learning",
            "Data analytics", "Database administration", "IT support and maintenance",
            "System integration", "ERP / CRM implementation", "IT consulting", "Hardware supply"
        ]},
        {"key": "technologies", "label": "Technologies, platforms and tools", "type": "textarea", "help": "Example: Python, Java, AWS, Azure, SQL, Linux."},
        {"key": "delivery_models", "label": "Delivery models", "type": "multiselect", "options": ["On-site", "Off-site", "Hybrid", "Managed services", "SaaS", "Project-based"]},
        {"key": "it_standards", "label": "IT/security standards and certifications", "type": "textarea"},
        {"key": "team_roles", "label": "Available technical roles and team size", "type": "textarea"},
        {"key": "support_sla", "label": "Support coverage / SLA capability", "type": "text"},
        {"key": "data_center_cloud", "label": "Cloud, hosting or data-centre capability", "type": "textarea"},
        {"key": "software_authorizations", "label": "OEM / reseller / technology partner authorizations", "type": "textarea"},
    ],
    "Electrical contracting": [
        {"key": "electrical_work_types", "label": "Electrical work categories", "type": "multiselect", "options": [
            "LT installation", "HT installation", "Substations", "Transformers", "Cabling",
            "Panels and switchgear", "Street lighting", "Solar / renewable electrical works",
            "Earthing and lightning protection", "Testing and commissioning", "Maintenance"
        ]},
        {"key": "electrical_license_class", "label": "Electrical contractor licence class / category", "type": "text"},
        {"key": "licensed_supervisors", "label": "Licensed supervisors / wiremen and qualifications", "type": "textarea"},
        {"key": "voltage_range", "label": "Voltage levels / capacity handled", "type": "text"},
        {"key": "electrical_safety", "label": "Safety approvals, permits and certifications", "type": "textarea"},
        {"key": "electrical_equipment", "label": "Tools, testing instruments and equipment", "type": "textarea"},
        {"key": "electrical_oem", "label": "OEM authorizations / approved makes", "type": "textarea"},
    ],
    "Civil construction": [
        {"key": "civil_work_types", "label": "Construction work categories", "type": "multiselect", "options": [
            "Buildings", "Roads and highways", "Bridges", "Water and drainage",
            "Earthworks", "Industrial structures", "Renovation", "Interior works",
            "Public infrastructure", "Repairs and maintenance"
        ]},
        {"key": "contractor_class", "label": "Contractor registration class / category", "type": "text"},
        {"key": "civil_project_values", "label": "Largest completed project values and scope", "type": "textarea"},
        {"key": "civil_equipment", "label": "Owned / leased construction equipment", "type": "textarea"},
        {"key": "civil_engineers", "label": "Engineers, supervisors and technical staff", "type": "textarea"},
        {"key": "civil_safety_quality", "label": "Safety, quality and environmental certifications", "type": "textarea"},
        {"key": "civil_material_approvals", "label": "Material / vendor approvals", "type": "textarea"},
    ],
    "Equipment supply": [
        {"key": "equipment_categories", "label": "Equipment / product categories supplied", "type": "textarea"},
        {"key": "brands_makes", "label": "Brands / makes supplied", "type": "textarea"},
        {"key": "dealer_status", "label": "OEM / authorized dealer / distributor status", "type": "text"},
        {"key": "authorization_documents", "label": "Product authorizations and supporting documents", "type": "textarea"},
        {"key": "supply_capacity", "label": "Supply capacity, lead time and geographic reach", "type": "textarea"},
        {"key": "warranty_service", "label": "Warranty, installation and after-sales service", "type": "textarea"},
        {"key": "product_standards", "label": "Product standards, test reports and quality approvals", "type": "textarea"},
        {"key": "inventory_facilities", "label": "Inventory, warehouse and logistics facilities", "type": "textarea"},
    ],
    "Consultancy & professional services": [
        {"key": "consultancy_domains", "label": "Consulting / professional service domains", "type": "textarea"},
        {"key": "professional_qualifications", "label": "Professional qualifications and memberships", "type": "textarea"},
        {"key": "consultancy_assignments", "label": "Relevant assignments and deliverables", "type": "textarea"},
        {"key": "consultancy_methodologies", "label": "Methods, standards and specialist tools", "type": "textarea"},
    ],
    "Manufacturing": [
        {"key": "manufactured_products", "label": "Products manufactured", "type": "textarea"},
        {"key": "manufacturing_capacity", "label": "Production capacity and facilities", "type": "textarea"},
        {"key": "factory_locations", "label": "Factory / plant locations", "type": "textarea"},
        {"key": "quality_certifications", "label": "Quality certifications and inspection capability", "type": "textarea"},
        {"key": "testing_lab", "label": "Testing laboratory / quality control facilities", "type": "textarea"},
        {"key": "manufacturing_approvals", "label": "Industry approvals, registrations and standards", "type": "textarea"},
    ],
    "Healthcare & medical supplies": [
        {"key": "healthcare_categories", "label": "Medical products / healthcare service categories", "type": "textarea"},
        {"key": "drug_device_licenses", "label": "Drug, medical-device or facility licences (where applicable)", "type": "textarea"},
        {"key": "regulatory_approvals", "label": "Regulatory approvals and product registrations", "type": "textarea"},
        {"key": "cold_chain", "label": "Cold-chain, storage and handling capability", "type": "textarea"},
        {"key": "clinical_technical_staff", "label": "Qualified clinical / technical staff", "type": "textarea"},
        {"key": "healthcare_service_network", "label": "Service network, installation and maintenance", "type": "textarea"},
    ],
    "Facility management": [
        {"key": "facility_services", "label": "Facility services offered", "type": "multiselect", "options": [
            "Housekeeping", "Building maintenance", "Electrical maintenance", "Plumbing",
            "HVAC", "Pest control", "Waste management", "Landscaping", "Helpdesk",
            "Integrated facility management"
        ]},
        {"key": "facility_staffing", "label": "Staffing capacity, supervisors and training", "type": "textarea"},
        {"key": "facility_equipment", "label": "Equipment and cleaning / maintenance machinery", "type": "textarea"},
        {"key": "facility_compliance", "label": "Labour, safety and statutory compliance", "type": "textarea"},
        {"key": "facility_sites", "label": "Sites / contract sizes currently serviced", "type": "textarea"},
    ],
    "Transport & logistics": [
        {"key": "fleet_types", "label": "Vehicle / fleet types and counts", "type": "textarea"},
        {"key": "transport_routes", "label": "Geographic routes and operating regions", "type": "textarea"},
        {"key": "transport_licenses", "label": "Transport permits, registrations and licences", "type": "textarea"},
        {"key": "warehouse_capacity", "label": "Warehouse, storage and handling capacity", "type": "textarea"},
        {"key": "tracking_systems", "label": "Fleet tracking, logistics systems and reporting", "type": "textarea"},
        {"key": "special_handling", "label": "Special handling / hazardous / temperature-controlled capability", "type": "textarea"},
    ],
    "Security services": [
        {"key": "security_services", "label": "Security services offered", "type": "multiselect", "options": [
            "Manned guarding", "Access control", "CCTV monitoring", "Event security",
            "Electronic security systems", "Escort services", "Control room operations"
        ]},
        {"key": "security_licenses", "label": "Security agency licences / approvals", "type": "textarea"},
        {"key": "security_staff", "label": "Guard / supervisor strength and training", "type": "textarea"},
        {"key": "security_equipment", "label": "Security equipment and monitoring capability", "type": "textarea"},
        {"key": "security_compliance", "label": "Labour, police verification and statutory compliance", "type": "textarea"},
    ],
    "Education & training": [
        {"key": "training_domains", "label": "Courses, training or education domains", "type": "textarea"},
        {"key": "accreditations", "label": "Accreditations, affiliations and approvals", "type": "textarea"},
        {"key": "faculty_profiles", "label": "Faculty / trainer qualifications and experience", "type": "textarea"},
        {"key": "training_facilities", "label": "Classrooms, labs, equipment and online platforms", "type": "textarea"},
        {"key": "training_capacity", "label": "Learner capacity and delivery modes", "type": "textarea"},
    ],
    "Agriculture & food supply": [
        {"key": "agri_products", "label": "Agricultural / food products and services", "type": "textarea"},
        {"key": "food_agri_licenses", "label": "Food safety, agricultural and trade licences", "type": "textarea"},
        {"key": "storage_processing", "label": "Storage, processing, packaging and cold-chain capability", "type": "textarea"},
        {"key": "sourcing_capacity", "label": "Sourcing, production and seasonal supply capacity", "type": "textarea"},
        {"key": "food_quality", "label": "Quality testing, traceability and standards", "type": "textarea"},
    ],
    "Other / custom sector": [
        {"key": "custom_sector_description", "label": "Describe the business sector and work performed", "type": "textarea"},
        {"key": "custom_sector_capabilities", "label": "Specialist capabilities, equipment, approvals or qualifications", "type": "textarea"},
    ],
}

SECTOR_OPTIONS = list(SECTOR_FIELDS.keys())


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default
    except (OSError, json.JSONDecodeError):
        st.warning(f"Could not read {path.name}; using default data.")
        return default


def write_json_safely(path: Path, data: dict[str, Any]) -> None:
    """Write JSON atomically to reduce the chance of a partially written profile."""
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temp_path.replace(path)


def records(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("tenders", "results", "records", "data"):
            if isinstance(data.get(key), list):
                return [x for x in data[key] if isinstance(x, dict)]
        return [data]
    return []


def launch(script: Path, logname: str) -> None:
    if not PYTHON.exists():
        st.error(f"Python environment not found: {PYTHON}")
        return
    if not script.exists():
        st.error(f"{script.name} not found in {ROOT}")
        return
    with (LOGS / logname).open("a", encoding="utf-8") as log:
        log.write(f"\n\n===== Started {datetime.now().isoformat(timespec='seconds')} =====\n")
        subprocess.Popen(
            [str(PYTHON), str(script)],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    st.success(f"{script.name} started. See dashboard_logs/{logname}.")


def tail(path: Path, limit: int = 12000) -> str:
    return path.read_text(encoding="utf-8", errors="replace")[-limit:] if path.exists() else "No log output yet."


def render_sector_field(field: dict[str, Any], sector: str, existing: dict[str, Any]) -> Any:
    """Render a sector-specific field and return its current value."""
    key = field["key"]
    label = field["label"]
    value = existing.get(key)
    widget_key = f"sector_{sector}_{key}".replace(" ", "_").replace("&", "and")
    help_text = field.get("help")

    if field["type"] == "multiselect":
        options = field["options"]
        default = value if isinstance(value, list) else []
        default = [item for item in default if item in options]
        return st.multiselect(label, options=options, default=default, key=widget_key, help=help_text)
    if field["type"] == "number":
        try:
            default_number = float(value) if value not in (None, "") else 0.0
        except (TypeError, ValueError):
            default_number = 0.0
        return st.number_input(label, min_value=0.0, value=default_number, key=widget_key, help=help_text)
    if field["type"] == "yesno":
        return st.selectbox(label, ["Unknown", "Yes", "No"], index=["Unknown", "Yes", "No"].index(value) if value in ["Unknown", "Yes", "No"] else 0, key=widget_key, help=help_text)
    if field["type"] == "text":
        return st.text_input(label, value=str(value or ""), key=widget_key, help=help_text)
    return st.text_area(label, value=str(value or ""), key=widget_key, help=help_text, height=100)


def render_company_profile() -> None:
    st.subheader("Company Profile")
    st.write(
        "Select every sector your company operates in. The form automatically displays "
        "shared fields and the qualifications relevant to each selected sector."
    )

    profile = read_json(COMPANY_PROFILE, {})
    if not isinstance(profile, dict):
        profile = {}
    sector_details = profile.get("sector_details", {})
    if not isinstance(sector_details, dict):
        sector_details = {}

    saved_sectors = [s for s in profile.get("business_sectors", []) if s in SECTOR_OPTIONS]
    selected_sectors = st.multiselect(
        "Company type / business sectors",
        options=SECTOR_OPTIONS,
        default=saved_sectors,
        key="company_sector_selector",
        help="Select one or multiple sectors. The fields below update when your selection changes.",
    )

    with st.form("company_profile_form", clear_on_submit=False):
        st.markdown("### 1. Shared company information")
        col1, col2 = st.columns(2)
        with col1:
            company_name = st.text_input("Registered company name", value=str(profile.get("company_name", "")))
            registration_number = st.text_input("Company / business registration number", value=str(profile.get("registration_number", "")))
            company_type = st.selectbox(
                "Legal entity type",
                ["", "Private limited", "Public limited", "LLP", "Partnership", "Proprietorship", "Trust / Society / NGO", "Government entity", "Other"],
                index=["", "Private limited", "Public limited", "LLP", "Partnership", "Proprietorship", "Trust / Society / NGO", "Government entity", "Other"].index(profile.get("legal_entity_type", "")) if profile.get("legal_entity_type", "") in ["", "Private limited", "Public limited", "LLP", "Partnership", "Proprietorship", "Trust / Society / NGO", "Government entity", "Other"] else 0,
            )
            years_experience = st.number_input("Years of relevant business experience", min_value=0, max_value=150, value=int(profile.get("years_experience") or 0))
            employee_count = st.number_input("Approximate employee count", min_value=0, max_value=10_000_000, value=int(profile.get("employee_count") or 0))
        with col2:
            company_description = st.text_area("Company description and core capabilities", value=str(profile.get("description", "")), height=100)
            head_office = st.text_input("Head office location", value=str(profile.get("head_office", "")))
            operating_regions = st.text_area("States / regions / countries served", value=str(profile.get("operating_regions", "")), height=80)
            website = st.text_input("Company website", value=str(profile.get("website", "")))
            contact_email = st.text_input("Business contact email (optional)", value=str(profile.get("contact_email", "")))

        st.markdown("### 2. Financial and tender capacity")
        col1, col2 = st.columns(2)
        with col1:
            turnover = st.number_input("Annual turnover (INR; enter 0 if unknown)", min_value=0.0, value=float(profile.get("annual_turnover_inr") or 0.0))
            turnover_year = st.text_input("Turnover financial year(s)", value=str(profile.get("turnover_financial_years", "")), help="Example: FY 2023-24, FY 2024-25.")
            net_worth = st.number_input("Net worth (INR; enter 0 if unknown)", min_value=0.0, value=float(profile.get("net_worth_inr") or 0.0))
        with col2:
            bank_solvency = st.text_input("Bank solvency / credit limits (if applicable)", value=str(profile.get("bank_solvency", "")))
            bid_capacity = st.text_area("Bid capacity / working capital / financial resources", value=str(profile.get("financial_capacity", "")), height=80)
            tax_registrations = st.text_area("Tax and statutory registrations (GSTIN, PAN, etc.)", value=str(profile.get("tax_registrations", "")), height=80)

        st.markdown("### 3. Shared experience, credentials and resources")
        projects = st.text_area(
            "Relevant completed projects / contracts",
            value=str(profile.get("completed_projects", "")),
            height=120,
            help="For each project, include client, scope, contract value, dates, completion status and evidence where available.",
        )
        certifications = st.text_area("Company certifications and quality standards", value=str(profile.get("certifications", "")), height=90)
        licenses = st.text_area("Licences, registrations, empanelments and approvals", value=str(profile.get("licenses_approvals", "")), height=90)
        technical_staff = st.text_area("Technical staff, professional qualifications and key personnel", value=str(profile.get("technical_staff", "")), height=90)
        equipment = st.text_area("Equipment, facilities, tools and infrastructure available", value=str(profile.get("equipment_facilities", "")), height=90)
        exclusions = st.text_area("Known limitations / exclusions (optional)", value=str(profile.get("known_limitations", "")), height=70)

        st.markdown("### 4. Sector-specific information")
        sector_values: dict[str, dict[str, Any]] = {}
        if not selected_sectors:
            st.info("Select at least one business sector above to display its specific fields.")
        for sector in selected_sectors:
            with st.expander(f"{sector} details", expanded=True):
                sector_existing = sector_details.get(sector, {})
                if not isinstance(sector_existing, dict):
                    sector_existing = {}
                values = {}
                for field in SECTOR_FIELDS[sector]:
                    values[field["key"]] = render_sector_field(field, sector, sector_existing)
                sector_values[sector] = values

        st.markdown("### 5. Custom company-specific fields")
        st.caption("Add any qualification not covered above. Use one entry per line in the format: Field name | Value. Leave a value blank if it is unknown.")
        custom_text = st.text_area(
            "Custom fields",
            value=str(profile.get("custom_fields_text", "")),
            height=120,
            placeholder="Government empanelment | State PWD\nSpecialized equipment | Equipment model / capacity\nOther qualification | Details",
        )
        submitted = st.form_submit_button("Save company profile", type="primary")

    if submitted:
        errors = []
        if not company_name.strip():
            errors.append("Registered company name is required.")
        if not company_description.strip():
            errors.append("Company description is required.")
        if not selected_sectors:
            errors.append("Select at least one company sector.")

        if contact_email.strip() and ("@" not in contact_email.strip() or "." not in contact_email.strip().split("@")[-1]):
            errors.append("Enter a valid business contact email, or leave it blank.")
        if website.strip() and not (website.strip().startswith("https://") or website.strip().startswith("http://")):
            errors.append("Website should begin with http:// or https://, or be left blank.")
        try:
            custom_fields = []
            for line in custom_text.splitlines():
                line = line.strip()
                if not line:
                    continue
                if "|" not in line:
                    errors.append(f"Custom field needs 'Field name | Value' format: {line}")
                    continue
                name, value = line.split("|", 1)
                if not name.strip():
                    errors.append(f"Custom field name is missing: {line}")
                    continue
                custom_fields.append({"name": name.strip(), "value": value.strip()})
        except Exception:
            custom_fields = []

        if errors:
            for error in errors:
                st.error(error)
        else:
            old_sector_details = dict(sector_details)
            old_sector_details.update(sector_values)
            saved_profile = {
                "schema_version": 1,
                "company_name": company_name.strip(),
                "registration_number": registration_number.strip(),
                "legal_entity_type": company_type,
                "description": company_description.strip(),
                "head_office": head_office.strip(),
                "operating_regions": operating_regions.strip(),
                "website": website.strip(),
                "contact_email": contact_email.strip(),
                "years_experience": int(years_experience) if years_experience > 0 else None,
                "employee_count": int(employee_count) if employee_count > 0 else None,
                "business_sectors": selected_sectors,
                "annual_turnover_inr": turnover if turnover > 0 else None,
                "turnover_financial_years": turnover_year.strip(),
                "net_worth_inr": net_worth if net_worth > 0 else None,
                "bank_solvency": bank_solvency.strip(),
                "financial_capacity": bid_capacity.strip(),
                "tax_registrations": tax_registrations.strip(),
                "completed_projects": projects.strip(),
                "certifications": certifications.strip(),
                "licenses_approvals": licenses.strip(),
                "technical_staff": technical_staff.strip(),
                "equipment_facilities": equipment.strip(),
                "known_limitations": exclusions.strip(),
                "sector_details": old_sector_details,
                "custom_fields_text": custom_text,
                "custom_fields": custom_fields,
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            }
            try:
                write_json_safely(COMPANY_PROFILE, saved_profile)
                st.success(f"Company profile saved to {COMPANY_PROFILE.name}.")
                st.caption("Unknown numeric values are stored as null, not treated as proof of eligibility.")
                st.json(saved_profile)
            except OSError as exc:
                st.error(f"Could not save company profile: {exc}")

    if COMPANY_PROFILE.exists():
        st.caption(f"Profile storage: {COMPANY_PROFILE}")
        st.caption("Saved profile is local to this project folder. Protect company and financial information appropriately.")


config = read_json(CONFIG, {"enabled": False, "time": "09:30", "run_pdf_after_crawl": False, "keywords": ["solar", "construction", "electrical"], "max_pages": 10, "max_results": 100})
tenders = records(read_json(TENDERS, []))
pdfs = records(read_json(PDF_RESULTS, []))

page = st.sidebar.radio(
    "NAVIGATION",
    ["Overview", "Tender listings", "Company Profile", "Eligibility matching", "Schedule & keywords", "Logs & tools"],
)
st.sidebar.markdown("---")
st.sidebar.caption("Local dashboard · Files stay on this Mac")
if st.sidebar.button("↻ Refresh dashboard", use_container_width=True):
    st.rerun()
st.markdown(
    '<div class="hero"><h1>📋 Tender Intelligence</h1><p>Monitor government bids, matching opportunities, and tender documents.</p></div>',
    unsafe_allow_html=True,
)

pdf_count = sum(str(x.get("status", "")).lower() in {"downloaded", "success", "ok"} for x in pdfs)
last_update = datetime.fromtimestamp(TENDERS.stat().st_mtime).strftime("%d %b %Y, %I:%M %p") if TENDERS.exists() else "No results yet"

if page == "Overview":
    cols = st.columns(4)
    metrics = [
        ("Bids in results", len(tenders)),
        ("PDF downloads", pdf_count),
        ("Scheduler", "Enabled" if config.get("enabled") else "Disabled"),
        ("Last results update", last_update),
    ]
    for column, (label, value) in zip(cols, metrics):
        column.markdown(f'<div class="metric"><small>{label}</small><h2>{value}</h2></div>', unsafe_allow_html=True)

    st.subheader("Latest matching tenders")
    if tenders:
        df = pd.DataFrame(tenders)
        columns = [x for x in ["bid_id", "item_description", "department", "quantity", "end_date"] if x in df.columns]
        st.dataframe(df[columns] if columns else df, use_container_width=True, hide_index=True)
    else:
        st.info("No tender data found. Run the crawler or check that tender_results.json exists.")

    col_a, col_b = st.columns(2)
    with col_a:
        if st.button("▶ Run tender crawler", type="primary", use_container_width=True):
            launch(CRAWLER, "crawler.log")
    with col_b:
        if st.button("📄 Process tender PDFs", use_container_width=True):
            launch(PDF_SCRIPT, "pdf_scraper.log")

elif page == "Tender listings":
    st.subheader("Tender listings")
    if not tenders:
        st.info("No tender records yet. Run tender_scrapper.py first.")
    else:
        df = pd.DataFrame(tenders)
        query = st.text_input("Search bids", placeholder="Bid ID, description, department…")
        if query:
            mask = df.astype(str).apply(lambda column: column.str.contains(query, case=False, na=False)).any(axis=1)
            df = df[mask]
        st.dataframe(
            df,
            use_container_width=True,
            hide_index=True,
            column_config={"bid_url": st.column_config.LinkColumn("Bid link", display_text="Open bid")},
        )
        st.caption(f"{len(df)} record(s) shown from tender_results.json.")

elif page == "Company Profile":
    render_company_profile()

elif page == "Eligibility matching":
    st.subheader("Company–tender suitability")
    st.write(
        "Compare your saved company profile with collected tender descriptions and downloaded PDFs. "
        "This is a transparent screening aid, not a legal eligibility decision. Verify every condition in the official bid document."
    )
    profile_data = read_json(COMPANY_PROFILE, {})
    if not COMPANY_PROFILE.exists() or not isinstance(profile_data, dict) or not profile_data.get("company_name"):
        st.warning("Save a complete Company Profile first.")
    elif not TENDERS.exists():
        st.warning("No tender_results.json found. Run the tender crawler first.")
    else:
        st.caption("The matcher uses locally saved tender records and PDFs; it does not change the crawler, PDF scraper, or scheduler settings.")
        if st.button("🔎 Run suitability matching", type="primary"):
            launch(MATCHER_SCRIPT, "eligibility_matcher.log")
        match_data = read_json(MATCH_RESULTS, {})
        match_records = records(match_data)
        if match_records:
            match_df = pd.DataFrame(match_records)
            display_cols = [c for c in ["bid_id", "item_description", "department", "suitability_score", "match_level", "score_components", "requirement_summary", "pdf_text_status"] if c in match_df.columns]
            st.dataframe(match_df[display_cols] if display_cols else match_df, use_container_width=True, hide_index=True)
            st.download_button("Download matching report (JSON)", data=json.dumps(match_data, indent=2, ensure_ascii=False), file_name="eligibility_results.json", mime="application/json")
            st.caption(f"Report last generated: {match_data.get('generated_at', 'timestamp unavailable') if isinstance(match_data, dict) else 'timestamp unavailable'}")
            if not match_df.empty and "bid_id" in match_df.columns:
                labels = match_df["bid_id"].astype(str).tolist()
                selected_bid = st.selectbox("Inspect tender evidence", labels, key="inspect_eligibility_bid")
                selected_rows = match_df[match_df["bid_id"].astype(str) == selected_bid]
                if not selected_rows.empty:
                    detail = selected_rows.iloc[0].to_dict()
                    st.markdown("#### Matching explanation")
                    st.write({key: detail.get(key) for key in ["suitability_score", "match_level", "score_components", "matched_capabilities", "matched_sector_hints", "similarity_notes"] if key in detail})
                    st.markdown("#### Potential requirements — verify against the official tender")
                    requirements = detail.get("potential_requirements", [])
                    if isinstance(requirements, list) and requirements:
                        st.dataframe(pd.DataFrame(requirements), use_container_width=True, hide_index=True)
                    else:
                        st.info("No potential requirement clauses were extracted from the available text. This does not mean the tender has no mandatory conditions.")
                    st.markdown("#### Evidence snippets")
                    snippets = detail.get("evidence_snippets", [])
                    if snippets:
                        for snippet in snippets:
                            st.write(f"• {snippet}")
                    else:
                        st.info("No keyword-based evidence snippets were found.")
                    flags = detail.get("review_flags", [])
                    if flags:
                        st.markdown("#### Review flags")
                        for flag in flags:
                            st.warning(flag)
        else:
            st.info("No matching report yet. Click ‘Run suitability matching’ after crawling tenders and downloading available PDFs.")

elif page == "Schedule & keywords":
    st.subheader("Schedule & keyword settings")
    st.info("Save settings here. Automatic execution requires scheduler.py to be running in the background.")
    try:
        default_time = datetime.strptime(str(config.get("time", "09:30")), "%H:%M").time()
    except ValueError:
        default_time = datetime.strptime("09:30", "%H:%M").time()

    with st.form("settings"):
        enabled = st.toggle("Enable daily automatic crawl", value=bool(config.get("enabled", False)))
        run_time = st.time_input("Daily run time (Mac local time)", value=default_time)
        run_pdf = st.checkbox("Run PDF scraper after each scheduled crawl", value=bool(config.get("run_pdf_after_crawl", False)))
        keywords = st.text_input("Keywords (comma-separated)", value=", ".join(config.get("keywords", ["solar", "construction", "electrical"])))
        max_pages = st.number_input("Maximum listing pages per crawl", min_value=1, max_value=500, value=int(config.get("max_pages", 10)), step=1, help="Use a reasonable cap to avoid excessive requests.")
        save = st.form_submit_button("Save settings", type="primary")

    if save:
        new = {
            "enabled": enabled,
            "time": run_time.strftime("%H:%M"),
            "run_pdf_after_crawl": run_pdf,
            "keywords": [x.strip() for x in keywords.split(",") if x.strip()],
            "max_pages": int(max_pages),
            "max_results": int(config.get("max_results", 100)),
            "max_tenders_to_check": int(config.get("max_tenders_to_check", 100)),
            "max_pdf_size_mb": int(config.get("max_pdf_size_mb", 20)),
            "request_delay_seconds": int(config.get("request_delay_seconds", 1)),
            "page_delay_seconds": int(config.get("page_delay_seconds", 2)),
        }
        try:
            write_json_safely(CONFIG, new)
            st.success("Saved to scheduler_config.json. The scheduler reads the time setting automatically.")
            st.success("Both scrapers now read the shared keywords from scheduler_config.json. The next run will use these settings.")
            st.json(new)
        except OSError as exc:
            st.error(f"Could not save scheduler settings: {exc}")
    else:
        st.caption(f"Config file: {CONFIG}")

elif page == "Logs & tools":
    st.subheader("Crawler controls & logs")
    col_a, col_b = st.columns(2)
    with col_a:
        if st.button("▶ Run crawler now", type="primary", use_container_width=True):
            launch(CRAWLER, "crawler.log")
    with col_b:
        if st.button("📄 Run PDF scraper now", use_container_width=True):
            launch(PDF_SCRIPT, "pdf_scraper.log")

    for title, filename in [
        ("Crawler log", "crawler.log"),
        ("PDF scraper log", "pdf_scraper.log"),
        ("Scheduler log", "scheduler.log"),
    ]:
        with st.expander(title, expanded=(title == "Crawler log")):
            st.code(tail(LOGS / filename), language="text")

st.divider()
st.caption("Local prototype. Keep crawl frequency reasonable and comply with GeM access rules.")
