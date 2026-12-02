"""Small shared profile contract, normalization and legacy projection. No inference or tender logic."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Evidence(Model):
    document_id: str
    page: int
    quote: str


class FieldEvidence(Evidence):
    path: str


class Identity(Model):
    legal_name: str = ""
    entity_type: str = ""
    registration_number: str = ""
    incorporation_date: str | None = None
    registered_address: str = ""
    head_office: str = ""
    pan: str = ""
    gstin: str = ""


class Role(Model):
    role: str
    scope: str = ""


class Business(Model):
    description: str = ""
    products_services: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    operating_regions: list[str] = Field(default_factory=list)
    roles: list[Role] = Field(default_factory=list)


class Recognition(Model):
    status: Literal["unknown", "yes", "no"] = "unknown"
    number: str = ""
    category: Literal["Micro", "Small", "Medium"] | None = None
    registration_date: str | None = None
    classification_date: str | None = None
    valid_until: str | None = None
    scope: str = ""
    evidence: list[Evidence] = Field(default_factory=list)


class Recognitions(Model):
    startup: Recognition = Field(default_factory=Recognition)
    msme: Recognition = Field(default_factory=Recognition)


class Financial(Model):
    kind: Literal["turnover", "net_worth", "working_capital", "financial_capacity", "solvency", "credit_facility"]
    amount_raw: str
    currency: str | None = None
    scale: str | None = None
    financial_year: str | None = None
    as_of: str | None = None
    owner: str = ""
    evidence: list[Evidence] = Field(default_factory=list)


class Project(Model):
    reference: str = ""
    title: str = ""
    scope: str = ""
    client: str = ""
    client_category: str = ""
    owner: str = ""
    contract_value_raw: str | None = None
    executed_value_raw: str | None = None
    currency: str | None = None
    scale: str | None = None
    order_date: str | None = None
    start_date: str | None = None
    completion_date: str | None = None
    status: Literal["unknown", "ordered", "ongoing", "completed", "cancelled"] = "unknown"
    quantity: str | None = None
    unit: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)


class Experience(Model):
    stated_business_years: int | None = None
    domain_experience: str = ""
    projects: list[Project] = Field(default_factory=list)


class Credential(Model):
    name: str
    type: str = ""
    number: str = ""
    issuer: str = ""
    holder: str = ""
    issue_date: str | None = None
    expiry_date: str | None = None
    scope: str = ""
    status: Literal["unknown", "held", "not_held", "expired", "revoked"] = "unknown"
    evidence: list[Evidence] = Field(default_factory=list)


class Resources(Model):
    employee_count: int | None = None
    technical_staff: str = ""
    equipment_facilities: str = ""
    epf_esi_references: str = ""


class Company(Model):
    identity: Identity = Field(default_factory=Identity)
    business: Business = Field(default_factory=Business)
    recognition: Recognitions = Field(default_factory=Recognitions)
    financials: list[Financial] = Field(default_factory=list)
    experience: Experience = Field(default_factory=Experience)
    credentials: list[Credential] = Field(default_factory=list)
    resources: Resources = Field(default_factory=Resources)
    evidence: list[FieldEvidence] = Field(default_factory=list)


class Extraction(Model):
    companies: list[Company]
    warnings: list[str] = Field(default_factory=list)


def compact(value):
    return " ".join(str(value or "").split())


def identity(value):
    return re.sub(r"[^\w]", "", compact(value).casefold())


def money(raw, currency=None, scale=None):
    text = compact(raw).replace("₹", "INR ").replace("−", "-")
    text = re.sub(r"\bIndian\s+(?=rupees\b)", "", text, flags=re.I)
    if compact(currency).upper() in ("", "I", "INR"):
        # PDF text often renders the rupee sign as a letter I stuck to the digits (I2,00,00,000); approved as INR.
        text = re.sub(r"(?<![A-Za-z])I(?=\s?\d)", "INR ", text)
        currency = "INR" if compact(currency) == "I" else currency
    detected = re.findall(r"\b(INR|USD|EUR|GBP|Rs\.?|rupees)\b", text, re.I)
    currency = compact(currency).upper().rstrip(".") or (detected[0].upper().rstrip(".") if detected else None)
    currency = {"RS": "INR", "RUPEES": "INR", "₹": "INR"}.get(currency, currency)
    explicit={ {'RS':'INR','RUPEES':'INR'}.get(c.upper().rstrip('.'),c.upper()) for c in detected }
    if len(explicit)>1 or explicit and currency not in explicit:
        raise ValueError('Currency conflicts with the amount literal. Correct the currency attribution.')
    if not currency or not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Specify the currency; no currency was established.")
    text = re.sub(r"\b(?:INR|USD|EUR|GBP|rupees)\b|\bRs\.?", "", text, flags=re.I).strip()
    match = re.fullmatch(r"([+-]?\d[\d,]*(?:\.\d+)?)\s*(lakh[s]?|lac[s]?|crore[s]?|cr|million[s]?|billion[s]?|thousand[s]?)?\s*(?:/-)?", text, re.I)
    if not match:
        raise ValueError("Enter one unambiguous amount; check the original value and currency.")
    number, embedded = match.groups()
    integer = number.lstrip("+-").split(".")[0]
    if "," in integer and not (re.fullmatch(r"\d{1,3}(?:,\d{3})+", integer) or re.fullmatch(r"\d{1,2}(?:,\d{2})*,\d{3}", integer)):
        raise ValueError("Check the amount's comma grouping.")
    factors = {"": 1, "unit": 1, "units": 1, "rupees": 1, "lakh": 100000, "lakhs": 100000, "lac": 100000, "lacs": 100000, "crore": 10000000, "crores": 10000000, "cr": 10000000, "million": 1000000, "millions": 1000000, "billion": 1000000000, "billions": 1000000000, "thousand": 1000, "thousands": 1000}
    supplied = compact(scale).casefold()
    if supplied not in factors or (embedded and supplied and factors[embedded.casefold()] != factors[supplied]):
        raise ValueError("Check the amount's monetary scale.")
    try:
        amount = Decimal(number.replace(",", "")) * factors[(embedded or supplied).casefold()]
        if not amount.is_finite() or abs(amount) > Decimal("1e16") or amount != amount.quantize(Decimal(".01")):
            raise ValueError("Amount is outside the supported range or precision.")
    except InvalidOperation:
        raise ValueError("Check the numeric amount.") from None
    return float(amount), currency


def financial_year(raw):
    text = re.sub(r"(?i)financial\s+year|F\.?\s*Y\.?\s*(?=\d)|\bFY\b", "", compact(raw)).strip().replace("–", "-").replace("—", "-")
    match = re.fullmatch(r"(\d{4})\s*[-/]\s*(\d{2}|\d{4})", text)
    if not match or int(match[2]) not in {(int(match[1]) + 1) % 100, int(match[1]) + 1}:
        raise ValueError("Specify a consecutive financial year, such as 2024-25.")
    return f"{match[1]}-{(int(match[1])+1)%100:02d}"


def normalized_date(raw):
    if not raw:
        return None
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", compact(raw), flags=re.I)
    match = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", text)
    if match:
        a, b, year = map(int, match.groups())
        if a <= 12 and b <= 12 and a != b:
            raise ValueError("Confirm day/month order using an ISO date (YYYY-MM-DD).")
        return date(year, b if a > 12 or a == b else a, a if a > 12 or a == b else b).isoformat()
    for fmt in ["%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%d.%m.%Y", "%B %d, %Y"]:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError("Enter an unambiguous date (YYYY-MM-DD).")


def valid_pan(value):
    return bool(re.fullmatch(r"[A-Z]{3}[ABCFGHLJPT][A-Z][0-9]{4}[A-Z]", value))


def valid_gstin(value):
    if not re.fullmatch(r"\d{2}[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", value):
        return False
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    total = sum(sum(divmod(alphabet.index(c) * (1 if i % 2 == 0 else 2), 36)) for i, c in enumerate(value[:14]))
    return alphabet[-total % 36] == value[-1]


def normalize_company(raw, documents=None, baseline=None, skipped=None, manual_paths=None, reviewed=False):
    """Return useful values plus isolated issues; never turn review into verification."""
    data = Company.model_validate(raw).model_dump()
    original = Company.model_validate(baseline).model_dump() if baseline else None
    documents = documents or []
    pages = {(d["document_id"], p["page"]): p["text"] for d in documents for p in d["pages"]}
    issues, provenance = [], {}
    skipped = set(skipped or [])
    manual_paths = set(manual_paths or [])
    normalized = json.loads(json.dumps(data))

    def issue(path, message, candidate):
        issues.append({"path": path, "message": message, "candidate": candidate})

    def supported(refs):
        return bool(refs) and all((ref["document_id"], ref["page"]) in pages and len(compact(ref["quote"])) >= 4 and compact(ref["quote"]) in compact(pages[(ref["document_id"], ref["page"])]) for ref in refs)

    def clipped_negative(refs):
        for ref in refs:
            text=compact(pages.get((ref['document_id'],ref['page']),''));quote=compact(ref['quote']);start=text.find(quote)
            if start>=0 and re.search(r'\b(?:not(?:\s+yet)?|assumed|simulated)\s*$',text[max(0,start-25):start],re.I):return True
        return False

    def source_context(refs):
        # Include the actual source line so a quote cannot hide a trailing "assumed" qualifier.
        context=[]
        for ref in refs:
            text=pages.get((ref['document_id'],ref['page']),'');quote=compact(ref['quote'])
            context.extend(line for line in text.splitlines() if quote and quote in compact(line))
        return ' '.join(context) or ' '.join(e['quote'] for e in refs)

    def origin(path, value, refs, old_value):
        if any(path==p or path.startswith(p+'.') or p.startswith(path+'.') for p in skipped):
            provenance[path] = {"basis": "unknown", "review": "skipped", "evidence": []}
            return False
        if value in [None,'',[],{}]:
            provenance[path]={'basis':'unknown','review':'unreviewed','evidence':[]}
            return True
        unchanged = original is not None and value == old_value and not any(path==p or path.startswith(p+'.') or p.startswith(path+'.') for p in manual_paths)
        # Recover literal source spans when the model omitted a redundant citation.
        # This uses the actual candidate and uploaded pages, never fixture answers.
        if unchanged and not refs and path in {'identity.legal_name','identity.entity_type','resources.employee_count','business.products_services','business.capabilities','business.operating_regions'}:
            values=value if isinstance(value,list) else [value]
            recovered=[]
            for candidate in values:
                if candidate is None:continue
                candidate=str(candidate)
                if not candidate.strip():continue
                matches=[]
                for (doc_id,page),text in pages.items():
                    for line in text.splitlines():
                        if compact(candidate).casefold() not in compact(line).casefold():continue
                        if path=='identity.legal_name' and compact(line).casefold()!=compact(candidate).casefold() and not re.match(r'(?:legal |company |business |registered )*name\s*:',line,re.I):continue
                        if path=='identity.entity_type' and not re.search(r'legal (?:entity type|constitution)|entity type|legal form',line,re.I):continue
                        if path=='identity.entity_type' and not re.search(r'(?<!\w)'+re.escape(candidate)+r'(?!\w)',line,re.I):continue
                        if path=='resources.employee_count' and (not re.search(r'total (?:company )?(?:employees|headcount)|company employed',line,re.I) or not re.search(r'(?<!\d)'+re.escape(candidate)+r'(?!\d)',line)):continue
                        matches.append({'document_id':doc_id,'page':page,'quote':line})
                # Repetition of the same literal across supplied documents is not a conflict.
                if matches:recovered.append(matches[0])
            if len(recovered)==len(values):refs=recovered
        if not unchanged:
            provenance[path] = {"basis": "self_declared", "review": "confirmed" if reviewed else "corrected" if original else "unreviewed", "evidence": []}
            return True
        if supported(refs):
            provenance[path] = {"basis": "document_supported", "review": "confirmed" if reviewed else "unreviewed", "evidence": refs}
            return True
        provenance[path] = {"basis": "unknown", "review": "unreviewed", "evidence": []}
        if value not in [None, "", [], {}]:
            issue(path, "Supporting quotation is missing or does not match the uploaded page. Correct or skip this value.", value)
        return False

    # Ordinary values use compact optional field citations. Qualification records carry their own.
    for group in ["identity", "business", "resources"]:
        for key, value in data[group].items():
            path = f"{group}.{key}"
            refs = [{k: v for k, v in e.items() if k != "path"} for e in data["evidence"] if e["path"] == path]
            old = original[group][key] if original else None
            if not origin(path, value, refs, old):
                normalized[group][key] = None if value is None or isinstance(value, int) else [] if isinstance(value, list) else ""
    # An extracted identity needs its actual name in its supporting quotation.
    name_path = "identity.legal_name"
    name_proof = provenance[name_path]
    if name_proof["basis"] == "document_supported" and not any(identity(data['identity']['legal_name']) in identity(e['quote']) for e in name_proof['evidence']):
        issue(name_path, "Company name is not supported by its quotation. Confirm the intended subject manually.", data['identity']['legal_name'])
        normalized['identity']['legal_name'] = ""
    for key in ["pan", "gstin"]:
        value = re.sub(r'[\s-]+','',compact(normalized['identity'][key])).upper()
        normalized['identity'][key] = value
        if value and not (valid_pan(value) if key == 'pan' else valid_gstin(value)):
            issue(f"identity.{key}", "Identifier format/checksum is invalid. Correct or skip it; confirmation cannot validate it.", value)
            normalized['identity'][key] = ""
    pan, gstin = normalized['identity']['pan'], normalized['identity']['gstin']
    if pan and gstin and pan != gstin[2:12]:
        issue('identity.gstin', 'GSTIN contains a different PAN. Correct the company attribution or identifier.', gstin)
        normalized['identity']['gstin'] = ''
    for path, rec in [("recognition.startup", data['recognition']['startup']), ("recognition.msme", data['recognition']['msme'])]:
        old = original['recognition'][path.split('.')[-1]] if original else None
        active = rec['status'] != 'unknown' or bool(rec['number'])
        ok = origin(path, rec if active else None, rec['evidence'], old if active else None)
        target = normalized['recognition'][path.split('.')[-1]]
        if not ok:
            target['status'] = 'unknown'
        if active and provenance[path]['basis']=='document_supported':
            quotes=' '.join(e['quote'] for e in rec['evidence'])
            owner_pages=' '.join(pages.get((e['document_id'],e['page']),'') for e in rec['evidence'])
            if identity(data['identity']['legal_name']) not in identity(owner_pages) or rec['status']=='yes' and re.search(r'not\s+registered|not\s+recognized|assumed|simulated|fictional|unverified',quotes,re.I):
                target['status']='unknown';issue(path,'Recognition owner or positive status is not established by the cited content.',rec['number'])
            if rec['status']=='yes' and (not re.search(r'registered|registration|recognized|recognised|recognition|certificate',quotes,re.I) or rec['number'] and identity(rec['number']) not in identity(owner_pages)):
                target['status']='unknown';issue(path,'A number mention alone does not establish recognition. Supply the certificate or confirm as self-declared.',rec['number'])
        number = rec['number'].upper().strip()
        if number and path.endswith('msme') and not re.fullmatch(r'UDYAM-[A-Z]{2}-\d{2}-\d{7}', number):
            issue(path+'.number', 'Check the Udyam number format.', number); target['status'] = 'unknown'
        target['number'] = number
        if rec['status'] == 'yes' and not rec['number']:
            issue(path+'.number', 'Provide the recognition reference or skip the positive status.', None); target['status'] = 'unknown'
        if path.endswith('msme') and rec['status'] == 'yes' and rec['category'] is None:
            issue(path+'.category', 'Select the documented Micro, Small or Medium classification.', None)
    for group in ['financials', 'credentials']:
        for i, rec in enumerate(data[group]):
            path = f'{group}.{i}'
            old = next((r for r in original[group] if r == rec), None) if original else None
            ok = origin(path, rec, rec['evidence'], old)
            target = normalized[group][i]
            target['_source_paths'] = [path]
            target['usable'] = ok
            if group == 'financials':
                proof_quotes=' '.join(e['quote'] for e in rec['evidence']) if provenance[path]['basis']=='document_supported' else ''
                currency_patterns={'INR':r'₹|\bINR\b|\bRs\.?|rupees|(?-i:(?<![A-Za-z])I(?=\s?\d))','USD':r'\bUSD\b|US dollars','EUR':r'\bEUR\b|euros|€','GBP':r'\bGBP\b|British pounds|£'}
                found_currencies=[c for c,pattern in currency_patterns.items() if re.search(pattern,proof_quotes,re.I)]
                source_scales=re.findall(r'\b(lakhs?|lacs?|crores?|cr|millions?|billions?|thousands?)\b',proof_quotes,re.I)
                scale_key=lambda s: {'lacs':'lakh','lac':'lakh','cr':'crore'}.get(s.lower().rstrip('s'),s.lower().rstrip('s'))
                supplied_currency=rec['currency'] or (found_currencies[0] if len(found_currencies)==1 else None)
                supplied_scale=rec['scale'] or (source_scales[0] if len({scale_key(s) for s in source_scales})==1 else None)
                if rec['kind'] == 'turnover':
                    try: target['period'] = financial_year(rec['financial_year'])
                    except ValueError as error: target['usable']=False; issue(path+'.financial_year',str(error),rec['financial_year'])
                try:
                    target['value'], target['currency'] = money(rec['amount_raw'], supplied_currency, supplied_scale)
                    target['scale']=supplied_scale
                    if rec['kind'] == 'turnover':
                        if target['value'] < 0: raise ValueError('Turnover cannot be negative; check whether this is a loss/profit figure.')
                except ValueError as error:
                    target['value'] = None; target['usable'] = False; issue(path, str(error), rec['amount_raw'])
                if not rec['owner']:
                    target['usable'] = False; issue(path+'.owner', 'Confirm whose financial information this is.', rec['amount_raw'])
                if original and rec == old and provenance[path]['basis'] == 'document_supported':
                    quotes = ' '.join(e['quote'] for e in rec['evidence'])
                    if re.search(r'\bassumed|\bfictional|\billustrative|\bsimulated|\bunverified|not\s+(?:audited|certified)',source_context(rec['evidence']),re.I):
                        target['usable']=False;target['value']=None;issue(path,'Source marks this financial information as assumed, fictional or uncertified. Correct or skip.',rec['amount_raw'])
                    literal = re.search(r'[+-]?\d[\d,]*(?:\.\d+)?', rec['amount_raw'])
                    numbers = [m.replace(',','') for m in re.findall(r'[+-]?\d[\d,]*(?:\.\d+)?', quotes)]
                    owner_pages = ' '.join(pages.get((e['document_id'],e['page']), '') for e in rec['evidence'])
                    if not literal or literal[0].replace(',','') not in numbers or identity(rec['owner']) not in identity(owner_pages):
                        target['usable'] = False; target['value'] = None; issue(path,'Amount or company owner is not supported by the cited content. Correct or skip.',rec['amount_raw'])
                    if target.get('currency') == 'INR' and not re.search(r'₹|\bINR\b|\bRs\.?|rupees|(?-i:(?<![A-Za-z])I(?=\s?\d))',quotes,re.I):
                        target['usable'] = False; target['value'] = None; issue(path,'The quotation does not establish INR. Supply currency evidence or confirm as self-declared.',rec['amount_raw'])
                    if target.get('currency') in currency_patterns and target['currency'] not in found_currencies:
                        target['usable']=False;target['value']=None;issue(path,'The monetary currency is not supported by the cited content.',rec['currency'])
                    embedded=re.search(r'\b(lakhs?|lacs?|crores?|cr|millions?|billions?|thousands?)\b',rec['amount_raw'],re.I)
                    unit=(embedded[0] if embedded else supplied_scale)
                    if unit and scale_key(unit) not in {scale_key(s) for s in source_scales}:
                        target['usable']=False;target['value']=None;issue(path,'The monetary scale is not supported by the cited content. Correct the unit.',unit)
                    if rec['kind']=='turnover' and re.search(r'\bprofit\b',quotes,re.I) and not re.search(r'turnover|revenue|sales|receipts',quotes,re.I):
                        target['usable']=False;issue(path,'The source describes profit rather than annual turnover. Correct the financial measure.',rec['amount_raw'])
                    if rec['kind']=='turnover' and target.get('period'):
                        source_years=[]
                        for m in re.finditer(r'\d{4}\s*[-–—/]\s*(?:\d{4}|\d{2})',quotes):
                            try: source_years.append(financial_year(m[0]))
                            except ValueError: pass
                        if target['period'] not in source_years:
                            target['usable']=False; issue(path,'The cited financial row does not establish this financial year.',rec['financial_year'])
                if any(path==p or path.startswith(p+'.') or p.startswith(path+'.') for p in skipped):
                    target['value']=None;target['usable']=False
            else:
                if not ok:target['status']='unknown'
                if not rec['holder']:
                    target['usable'] = False; issue(path+'.holder', 'Confirm the credential holder.', rec['name'])
                if original and rec == old and provenance[path]['basis']=='document_supported':
                    quotes=' '.join(e['quote'] for e in rec['evidence'])
                    owner_pages=' '.join(pages.get((e['document_id'],e['page']),'') for e in rec['evidence'])
                    if identity(rec['name']) not in identity(quotes) or identity(rec['holder']) not in identity(owner_pages):
                        target['usable']=False;issue(path,'Credential name or holder is not supported by the cited content.',rec['name'])
                    if rec['status']=='held' and (re.search(r'not\s+certified|not\s+held|assumed|simulated|fictional|unverified',quotes,re.I) or clipped_negative(rec['evidence'])):
                        target['usable']=False;target['status']='unknown';issue(path+'.status','Source qualifies or negates this credential. Correct or skip the positive status.',rec['status'])
    projects = []
    for i, rec in enumerate(data['experience']['projects']):
        path = f'experience.projects.{i}'
        old = next((r for r in original['experience']['projects'] if r == rec), None) if original else None
        target = dict(rec);target['usable'] = origin(path, rec, rec['evidence'], old)
        target['_source_paths'] = [path]
        if not rec['owner']: target['usable'] = False; issue(path+'.owner', 'Confirm which company performed this project.', rec['title'])
        if original and rec == old and provenance[path]['basis']=='document_supported':
            quotes=' '.join(e['quote'] for e in rec['evidence'])
            owner_pages=' '.join(pages.get((e['document_id'],e['page']),'') for e in rec['evidence'])
            if identity(rec['owner']) not in identity(owner_pages) or not (rec['reference'] and identity(rec['reference']) in identity(quotes) or rec['title'] and identity(rec['title']) in identity(quotes)):
                target['usable']=False;issue(path,'Project identity/owner is not supported by the cited content.',rec['title'])
        if rec['status'] == 'completed' and original and rec == old:
            quotes=' '.join(e['quote'] for e in rec['evidence'])
            if provenance[path]['basis'] != 'document_supported' or not re.search(r'\bcompleted|completion|executed|delivered|accepted\b',quotes,re.I) or re.search(r'not\s+(?:completed|executed|delivered)|incomplete|assumed|simulated|fictional|unverified',quotes,re.I) or clipped_negative(rec['evidence']):
                target['status'] = 'unknown'; issue(path+'.status', 'Order/qualified evidence does not establish completed work.', rec['status'])
        for key in ['contract_value_raw','executed_value_raw']:
            if rec[key]:
                try: target[key.replace('_raw','')], _ = money(rec[key],rec['currency'],rec['scale'])
                except ValueError as error: issue(path+'.'+key,str(error),rec[key])
        projects.append(target)
    normalized['experience']['projects'] = projects
    for key in ['stated_business_years','domain_experience']:
        path = 'experience.'+key;value=data['experience'][key]
        refs=[{k:v for k,v in e.items() if k!='path'} for e in data['evidence'] if e['path']==path]
        if not origin(path,value,refs,original['experience'][key] if original else None): normalized['experience'][key]=None if key.endswith('years') else ''
    def dates(obj,path=''):
        if isinstance(obj,dict):
            for key,value in list(obj.items()):
                if key.endswith('_date') or key in {'as_of','valid_until'}:
                    if value:
                        try: obj[key]=normalized_date(value)
                        except ValueError as error: issue(path+key,str(error),value);obj[key]=None
                elif key not in {'evidence','provenance'}: dates(value,path+key+'.')
        elif isinstance(obj,list):
            for i,v in enumerate(obj): dates(v,path+str(i)+'.')
    dates(normalized)
    for key in ['employee_count']:
        if normalized['resources'][key] is not None and normalized['resources'][key] < 0:
            issue('resources.'+key,'Count cannot be negative.',normalized['resources'][key]);normalized['resources'][key]=None
    years=normalized['experience']['stated_business_years']
    if years is not None and not 0 <= years <= 150:
        issue('experience.stated_business_years','Enter a plausible documented business experience count.',years);normalized['experience']['stated_business_years']=None
    for path,value in [('resources.employee_count',normalized['resources']['employee_count']),('experience.stated_business_years',years)]:
        proof=provenance[path]
        if value is not None and proof['basis']=='document_supported':
            quotes=' '.join(e['quote'] for e in proof['evidence'])
            qualified = re.search(r'\b(?:assumed|estimated|fictional|simulated|unverified)\b',source_context(proof['evidence']),re.I)
            if qualified:
                group,key=path.split('.');normalized[group][key]=None;proof['basis']='unknown';issue(path,'The source labels this count as assumed or unverified. Confirm an actual count as self-declared or leave unknown.',value)
            elif not re.search(r'(?<!\d)'+re.escape(str(value))+r'(?!\d)',quotes) or path=='resources.employee_count' and re.search(r'EPF|covered employees|payroll coverage',quotes,re.I) and not re.search(r'total (?:company )?(?:employees|headcount)',quotes,re.I):
                group,key=path.split('.');normalized[group][key]=None;issue(path,'The quotation does not establish this company count; EPF coverage is not total headcount.',value)
    # Keep conflicting periods visible rather than choosing the last document.
    for rec in normalized['financials']:
        peers=[r for r in normalized['financials'] if r['kind']==rec['kind'] and identity(r['owner'])==identity(rec['owner']) and r.get('period')==rec.get('period') and r.get('financial_year')==rec.get('financial_year') and r.get('as_of')==rec.get('as_of') and r.get('currency')==rec.get('currency')]
        if len({r.get('value') for r in peers if r.get('value') is not None})>1:
            rec['usable']=False;issue('financials','Conflicting financial values for the same owner and period. Correct or skip the conflicting record.',rec['amount_raw'])
    issues=[i for i in issues if not any(i['path']==p or i['path'].startswith(p+'.') for p in skipped)]
    # Merge only records with explicit common references/owners and compatible contents.
    def merge_records(records, kind):
        result=[]
        for record in records:
            if kind=='financials':
                key=(identity(record['owner']),record['kind'],record.get('period'),record.get('as_of'),record.get('currency'),record.get('value')) if record.get('value') is not None else None
            elif kind=='projects':key=(identity(record['owner']),identity(record['reference'])) if record['owner'] and record['reference'] else None
            else:key=(identity(record['holder']),identity(record['number'])) if record['holder'] and record['number'] else None
            literal=lambda r:{k:v for k,v in r.items() if k not in {'evidence','_source_paths'}}
            existing=next((r for k,r in result if literal(r)==literal(record) or key is not None and k==key and r.get('usable') and record.get('usable')),None)
            if existing is None:result.append((key,record));continue
            combined=dict(existing);conflict=False
            for field,value in record.items():
                if field in {'evidence','usable','_source_paths'}:continue
                previous=combined.get(field)
                if previous in [None,'',[]]:combined[field]=value
                elif value in [None,'',[]] or previous==value:continue
                elif kind=='financials' and field in {'amount_raw','scale','financial_year'}:continue
                elif field in {'owner','holder'} and identity(previous)==identity(value):continue
                elif kind=='projects' and field=='status' and {previous,value}<={'ordered','ongoing','completed'}:combined[field]='completed' if 'completed' in {previous,value} else 'ongoing'
                else:conflict=True;break
            if conflict:result.append((key,record));continue
            combined['evidence']=list({json.dumps(e,sort_keys=True):e for e in existing['evidence']+record['evidence']}.values())
            combined['_source_paths']=existing['_source_paths']+record['_source_paths']
            existing.clear();existing.update(combined)
        return [r for _,r in result]
    normalized['financials']=merge_records(normalized['financials'],'financials')
    normalized['experience']['projects']=merge_records(normalized['experience']['projects'],'projects')
    normalized['credentials']=merge_records(normalized['credentials'],'credentials')
    # Published paths refer to the published arrays. Review actions retain their raw-input path.
    record_proofs={k:v for k,v in provenance.items() if re.match(r'^(?:financials|credentials|experience\.projects)\.\d+$',k)}
    for key in record_proofs:provenance.pop(key)
    path_map={}
    for group,records in [('financials',normalized['financials']),('credentials',normalized['credentials']),('experience.projects',normalized['experience']['projects'])]:
        for i,record in enumerate(records):
            paths=record.pop('_source_paths');path=f'{group}.{i}'
            proofs=[record_proofs[p] for p in paths]
            basis='unknown' if any(p['basis']=='unknown' for p in proofs) else 'self_declared' if any(p['basis']=='self_declared' for p in proofs) else 'document_supported'
            provenance[path]={'basis':basis,'review':'skipped' if all(p['review']=='skipped' for p in proofs) else 'confirmed' if reviewed and basis!='unknown' else 'unreviewed','evidence':record['evidence'] if basis=='document_supported' else []}
            for old_path in paths:path_map[old_path]=path
    for item in issues:
        match=re.match(r'^((?:financials|credentials|experience\.projects)\.\d+)(.*)$',item['path'])
        if match and match[1] in path_map:
            old_path=item['path'];item['path']=path_map[match[1]]+match[2]
            if item['path']!=old_path:item['input_path']=old_path
    normalized.update(version=1,provenance=provenance,issues=issues)
    # Past-work service types, derived from the completed projects and stored with them (nothing is stored without projects).
    try:
        from past_work_services import service_types
        owner_id=identity(normalized['identity']['legal_name'])
        completed=[p for p in normalized['experience']['projects'] if p.get('usable') and p.get('owner') and identity(p['owner'])==owner_id and p.get('status')=='completed']
        types=service_types(completed)
        if types: normalized['experience']['service_types']=types
    except Exception: pass
    return normalized


def projection(profile, preferences=None, mode=None):
    name=profile['identity']['legal_name']; info=profile['identity'];business=profile['business'];experience=profile['experience']
    own=lambda owner: bool(owner) and identity(owner)==identity(name)
    completed=[p for p in experience['projects'] if p.get('usable') and own(p['owner']) and p['status']=='completed']
    credentials=[c for c in profile['credentials'] if c.get('usable') and own(c['holder']) and c['status']=='held' and (not c.get('expiry_date') or c['expiry_date']>=date.today().isoformat())]
    # Annual observations are preserved by FY, never substituted for a tender-specific average.
    capacity=[r for r in profile['financials'] if r.get('usable') and own(r['owner']) and r['kind']=='financial_capacity' and r.get('currency')=='INR']
    result = {'company_name':name,'registration_number':info['registration_number'],'legal_entity_type':info['entity_type'],
        'description':'\n'.join(dict.fromkeys([business['description']]+business['products_services']+business['capabilities'])).strip(),
        'head_office':info['head_office'],'operating_regions':', '.join(business['operating_regions']),
        'employee_count':profile['resources']['employee_count'],'years_experience':experience['stated_business_years'],
        'annual_turnover_inr':None,'turnover_financial_years':'','net_worth_inr':None,
        'financial_capacity':f"INR {capacity[0]['value']}" if len(capacity)==1 else '',
        'tax_registrations':'; '.join(f'{k.upper()}: {info[k]}' for k in ['pan','gstin'] if info[k]),
        'completed_projects':'\n\n'.join(f"Project: {p['title']}\nClient: {p['client']}\nScope: {p['scope']}\nCompletion: completed" for p in completed),
        'certifications':'\n'.join(f"{c['name']} | Holder: {c['holder']} | Scope: {c['scope']}" for c in credentials if 'iso' in c['name'].lower() or 'bis' in c['name'].lower()),
        'licenses_approvals':'\n'.join(f"{c['name']} | {c['scope']}" for c in credentials if 'iso' not in c['name'].lower() and 'bis' not in c['name'].lower()),
        'technical_staff':profile['resources']['technical_staff'],'equipment_facilities':profile['resources']['equipment_facilities']}
    # Annual turnover: average of the latest (up to 3) consecutive usable INR financial years; net worth: the latest usable INR record.
    def fy_start(rec):
        try: return int(rec['period'][:4])
        except (KeyError, TypeError, ValueError): return None
    turnovers={}
    for r in profile['financials']:
        if r.get('usable') and own(r['owner']) and r['kind']=='turnover' and r.get('currency')=='INR' and r.get('value') is not None and fy_start(r) is not None:
            turnovers.setdefault(fy_start(r),r)
    if turnovers:
        latest=max(turnovers);chosen=[latest]
        while len(chosen)<3 and chosen[-1]-1 in turnovers: chosen.append(chosen[-1]-1)
        result['annual_turnover_inr']=round(sum(turnovers[y]['value'] for y in chosen)/len(chosen),2)
        result['turnover_financial_years']=', '.join(turnovers[y]['period'] for y in chosen)
        result['turnover_years_used']=len(chosen)
        if len(chosen)<3: result['turnover_note']=f"Average of {len(chosen)} usable financial year(s); fewer than 3 years are available."
    own_turnover=[r for r in profile['financials'] if own(r['owner']) and r['kind']=='turnover']
    if own_turnover and not turnovers:
        reasons=list(dict.fromkeys(i['message'] for i in profile.get('issues',[]) if i['path'].startswith('financials')))[:2]
        result['turnover_unusable_note']=f"{len(own_turnover)} turnover record(s) are in the profile but none is usable"+(f" ({' / '.join(reasons)})" if reasons else '')
    def when(r):
        if r.get('as_of'): return r['as_of']
        try: return f"{int(r['financial_year'][:4])+1}-03-31"
        except (KeyError, TypeError, ValueError): return ''
    worths=[r for r in profile['financials'] if r.get('usable') and own(r['owner']) and r['kind']=='net_worth' and r.get('currency')=='INR' and r.get('value') is not None]
    if worths:
        newest=max(when(r) for r in worths);tied={r['value'] for r in worths if when(r)==newest}
        if len(tied)==1: result['net_worth_inr']=tied.pop()
    prefs=preferences if isinstance(preferences,dict) else {}
    emd=prefs.get('max_emd_inr')
    result['max_emd_inr']=float(emd) if isinstance(emd,(int,float)) and not isinstance(emd,bool) and emd>=0 else None
    result['onboarding_mode']=mode if mode in ('Startup','MSME','Experienced Company') else None
    # Years of experience: the stated count, else whole years since the incorporation date.
    result['years_experience_source']=None
    rejected_years=next((i['message'] for i in profile.get('issues',[]) if i['path']=='experience.stated_business_years'),None)
    if experience['stated_business_years'] is None and rejected_years: result['years_experience_note']=f"years of experience were entered but not accepted ({rejected_years})"
    years_proof=profile.get('provenance',{}).get('experience.stated_business_years',{})
    if experience['stated_business_years'] is not None:
        result['years_experience_source']='stated in profile ('+('document-supported' if years_proof.get('basis')=='document_supported' else 'self-declared')+')'
    elif info.get('incorporation_date'):
        try:
            born=date.fromisoformat(info['incorporation_date']);today=date.today()
            result['years_experience']=today.year-born.year-((today.month,today.day)<(born.month,born.day))
            result['years_experience_source']='incorporation date '+info['incorporation_date']
        except ValueError: pass
    # Startup and MSE status are separate; each says what it rests on.
    today_iso=date.today().isoformat()
    def status(kind, label, proof_name, allowed_category):
        rec=profile['recognition'][kind];proof=profile.get('provenance',{}).get('recognition.'+kind,{})
        out={'is':False,'basis':None,'number':rec['number'],'category':rec['category']}
        live=rec['status']=='yes' and (not rec['valid_until'] or rec['valid_until']>=today_iso)
        if live and not allowed_category(rec['category']):
            out['note']='Medium enterprise recorded; it does not count as MSE.'
        elif live:
            verified=(rec['number'] and proof.get('basis')=='document_supported' and proof.get('review')=='confirmed'
                      and not any(i['path'].startswith('recognition.'+kind) for i in profile.get('issues',[])))
            out.update({'is':True,'basis':'document-verified' if verified else 'self-declared in profile'})
        elif mode==label:
            out.update({'is':True,'basis':'onboarding mode'})
        if out['is'] and out['basis']!='document-verified': out['note']=f'Upload {proof_name} proof with the bid.'
        return out
    result['startup_status']=status('startup','Startup','DPIIT',lambda c: True)
    result['mse_status']=status('msme','MSME','Udyam',lambda c: c in (None,'Micro','Small'))
    if result['startup_status']['is']: result['is_startup']=True
    if result['mse_status']['is']: result['is_mse']=True
    return result


def facts_from_saved(saved):
    """Profile facts for matching, computed from a saved company_profile.json (its company_profile_v1 block): the legacy projection plus
    turnover, net worth, maximum EMD, years and the Startup / MSE status. None when the file has no company_profile_v1."""
    block=(saved or {}).get('company_profile_v1')
    if not isinstance(block,dict) or not isinstance(block.get('company'),dict): return None
    return projection(block['company'],block.get('preferences'),block.get('mode'))
