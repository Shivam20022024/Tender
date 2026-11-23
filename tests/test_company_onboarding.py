import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest

from company_profile import Company, financial_year, money, normalized_date, normalize_company, projection, valid_pan
from company_profile_extract import ingest, extract_job, prepare, recover_explicit_net_worth


def company():
    value=Company().model_dump();value['identity']['legal_name']='Example Industrial LLP';value['business']['description']='Pump maintenance and calibration';return value


@pytest.mark.parametrize('raw,currency,scale,expected', [('1,50,00,000','INR',None,15000000),('1,500,000','INR',None,1500000),('1.25 crore','INR',None,12500000),('184.5','INR','lakh',18450000),('0','INR',None,0),('-25','INR','lakh',-2500000)])
def test_money(raw,currency,scale,expected):
    assert money(raw,currency,scale)[0]==expected


def test_rupee_prefix_and_compact_year():
    assert money('Rs. 2.5 lakh')[0]==250000
    assert financial_year('FY2024-25')=='2024-25'
    with pytest.raises(ValueError):money('USD 100','INR')


@pytest.mark.parametrize('raw,currency', [('I2,00,00,000',None),('12,345,67','INR'),('2 and 3','INR')])
def test_ambiguous_money(raw,currency):
    with pytest.raises(ValueError):money(raw,currency)


def test_year():
    assert financial_year('FY 2024–2025')=='2024-25'
    with pytest.raises(ValueError):financial_year('2024-26')


def test_manual_profile_recognition_does_not_follow_mode():
    p=normalize_company(company());assert not p['issues'];assert p['recognition']['startup']['status']=='unknown';assert p['provenance']['identity.legal_name']['basis']=='self_declared'


def test_invalid_id_cannot_be_confirmed():
    raw=company();raw['identity']['pan']='INVALID';p=normalize_company(raw,manual_paths=['identity.pan']);assert p['identity']['pan']=='';assert any(i['path']=='identity.pan' for i in p['issues']);assert not valid_pan('INVALID')


def test_bad_citation_is_not_support():
    raw=company();raw['evidence']=[{'path':'identity.legal_name','document_id':'x','page':1,'quote':'invented company quote'}]
    p=normalize_company(raw,[{'document_id':'x','pages':[{'page':1,'text':'unrelated page'}]}],raw)
    assert not p['identity']['legal_name'];assert p['provenance']['identity.legal_name']['basis']=='unknown'


def test_missing_name_citation_recovers_actual_literal_only():
    raw=company();pages=[{'document_id':'d','pages':[{'page':1,'text':'Example Industrial LLP\nPump maintenance and calibration'}]}]
    p=normalize_company(raw,pages,raw);assert p['identity']['legal_name']=='Example Industrial LLP';assert p['provenance']['identity.legal_name']['basis']=='document_supported'
    wrong=company();wrong['identity']['legal_name']='Absent Company';p=normalize_company(wrong,pages,wrong);assert not p['identity']['legal_name']


def test_extracted_evidence_is_not_human_confirmation():
    raw=company();pages=[{'document_id':'d','pages':[{'page':1,'text':'Example Industrial LLP'}]}]
    draft=normalize_company(raw,pages,raw);assert draft['provenance']['identity.legal_name']['review']=='unreviewed'
    reviewed=normalize_company(raw,pages,raw,reviewed=True);assert reviewed['provenance']['identity.legal_name']['review']=='confirmed'


def test_edit_loses_document_provenance():
    baseline=company();raw=company();raw['identity']['legal_name']='Corrected Company LLP'
    p=normalize_company(raw,[],baseline);assert p['identity']['legal_name']=='Corrected Company LLP';assert p['provenance']['identity.legal_name']['basis']=='self_declared'


def test_medium_and_startup_are_independent():
    raw=company();raw['recognition']['msme'].update(status='yes',number='UDYAM-MH-01-1234567',category='Medium')
    raw['recognition']['startup'].update(status='yes',number='DIPP12345')
    p=normalize_company(raw);assert p['recognition']['msme']['category']=='Medium';assert p['recognition']['startup']['status']=='yes';legacy=projection(p);assert 'udyam' not in str(legacy).lower();assert 'startup' not in str(legacy).lower()


def test_financial_owner_and_period_not_collapsed():
    raw=company();raw['financials']=[{'kind':'turnover','amount_raw':'2 crore','currency':'INR','financial_year':'2023-24','owner':'Example Industrial LLP'},{'kind':'turnover','amount_raw':'9 crore','currency':'INR','financial_year':'2023-24','owner':'Other OEM Ltd'}]
    p=normalize_company(raw);assert len(p['financials'])==2;assert projection(p)['annual_turnover_inr'] is None


def test_order_is_not_completion_and_networth_not_funding():
    raw=company();raw['experience']['projects']=[{'title':'Pump supply','owner':'Example Industrial LLP','status':'ordered'}];raw['financials']=[{'kind':'net_worth','amount_raw':'80 lakh','currency':'INR','owner':'Example Industrial LLP'}]
    p=projection(normalize_company(raw));assert p['completed_projects']=='';assert p['financial_capacity']=='';assert p['net_worth_inr'] is None


def test_complementary_project_reference_merge():
    raw=company();raw['experience']['projects']=[{'reference':'REF-01','title':'Pump commissioning','owner':'Example Industrial LLP','client':'Customer A','status':'ordered'},{'reference':'REF-01','owner':'Example Industrial LLP','completion_date':'2025-03-20','status':'completed'}]
    p=normalize_company(raw);projects=p['experience']['projects'];assert len(projects)==1;assert projects[0]['client']=='Customer A';assert projects[0]['status']=='completed';assert projects[0]['completion_date']=='2025-03-20'


def test_negated_completion_cannot_be_positive():
    raw=company();raw['experience']['projects']=[{'reference':'REF-1','title':'Pump project','owner':'Example Industrial LLP','status':'completed','evidence':[{'document_id':'d','page':1,'quote':'REF-1 Pump project is not completed.'}]}]
    pages=[{'document_id':'d','pages':[{'page':1,'text':'Example Industrial LLP\nREF-1 Pump project is not completed.'}]}]
    p=normalize_company(raw,pages,raw);assert p['experience']['projects'][0]['status']=='unknown';assert not projection(p)['completed_projects']


def test_profit_is_not_annual_turnover():
    raw=company();raw['financials']=[{'kind':'turnover','amount_raw':'2 lakh','currency':'INR','financial_year':'2024-25','owner':'Example Industrial LLP','evidence':[{'document_id':'d','page':1,'quote':'FY 2024-25 net profit INR 2 lakh'}]}]
    pages=[{'document_id':'d','pages':[{'page':1,'text':'Example Industrial LLP\nFY 2024-25 net profit INR 2 lakh'}]}]
    p=normalize_company(raw,pages,raw);assert not p['financials'][0]['usable'];assert any('profit' in i['message'] for i in p['issues'])


def test_currency_and_scale_from_actual_header():
    raw=company();raw['financials']=[{'kind':'turnover','amount_raw':'184.50','financial_year':'2024-25','owner':'Example Industrial LLP','evidence':[{'document_id':'d','page':1,'quote':'Annual turnover in INR lakh'},{'document_id':'d','page':1,'quote':'2024-25 184.50'}]}]
    pages=[{'document_id':'d','pages':[{'page':1,'text':'Example Industrial LLP\nAnnual turnover in INR lakh\n2024-25 184.50'}]}]
    p=normalize_company(raw,pages,raw);assert p['financials'][0]['value']==18450000;assert p['financials'][0]['usable']


def test_unsubstantiated_scale_does_not_inflate_amount():
    raw=company();raw['financials']=[{'kind':'turnover','amount_raw':'2','currency':'INR','scale':'crore','financial_year':'2024-25','owner':'Example Industrial LLP','evidence':[{'document_id':'d','page':1,'quote':'Annual turnover FY 2024-25 INR 2 lakh'}]}]
    pages=[{'document_id':'d','pages':[{'page':1,'text':'Example Industrial LLP\nAnnual turnover FY 2024-25 INR 2 lakh'}]}]
    p=normalize_company(raw,pages,raw);assert not p['financials'][0]['usable'];assert p['financials'][0]['value'] is None


def test_skipped_financials_are_unknown():
    raw=company();raw['financials']=[{'kind':'turnover','amount_raw':'2 lakh','currency':'INR','financial_year':'2024-25','owner':'Example Industrial LLP'}]
    p=normalize_company(raw,skipped=['financials']);assert p['financials'][0]['value'] is None;assert not p['financials'][0]['usable']


def test_conflicting_years_remain_unusable():
    raw=company();raw['financials']=[{'kind':'turnover','amount_raw':amount,'currency':'INR','owner':'Example Industrial LLP','financial_year':'2024-25'} for amount in ['2 lakh','3 lakh']]
    p=normalize_company(raw);assert all(not r['usable'] for r in p['financials']);assert any('Conflicting' in i['message'] for i in p['issues'])


def pdf(path,text):
    with pymupdf.open() as doc:
        page=doc.new_page();page.insert_text((30,50),text);doc.save(path)


def test_dedup_before_pdf_open(tmp_path):
    p=tmp_path/'one.pdf';pdf(p,'Example Industrial LLP\nPump maintenance and calibration')
    files=[{'path':str(p),'section':s} for s in ['financials','credentials']]
    with patch('company_profile_extract.pymupdf.open',wraps=pymupdf.open) as opened:
        docs,timing,_=ingest(files)
    assert opened.call_count==1;assert len(docs)==1;assert timing['duplicates']==1;assert docs[0]['pages'][0]['page']==1


def test_cross_section_and_no_saved_profile_mutation(tmp_path):
    uploads=tmp_path/'uploads';uploads.mkdir();pdf(uploads/'input.pdf','Example Industrial LLP\nAnnual turnover FY 2024-25 INR 20 lakh')
    (tmp_path/'request.json').write_text(json.dumps({'files':[{'stored_name':'input.pdf','section':'credentials'}]}))
    saved=tmp_path/'company_profile.json';saved.write_text('previous profile');before=hashlib.sha256(saved.read_bytes()).hexdigest()
    from company_profile import Extraction
    with patch('company_profile_extract.call_provider',return_value=(Extraction(companies=[Company.model_validate(company())]),{'api_seconds':0,'usage':{},'logical_calls':0})):
        result=extract_job(tmp_path)
    assert result['companies'];assert before==hashlib.sha256(saved.read_bytes()).hexdigest();assert json.loads((tmp_path/'documents.json').read_text())[0]['section']=='credentials'
    assert result['sources'][0]['section']=='credentials'
    reviewed=prepare({'company':result['companies'][0]['draft'],'subject_index':0},tmp_path)
    assert reviewed['sources'][0]['section']=='credentials'


def test_failed_provider_preserves_saved_profile(tmp_path):
    uploads=tmp_path/'uploads';uploads.mkdir();pdf(uploads/'input.pdf','Example Industrial LLP\nPump maintenance and calibration')
    (tmp_path/'request.json').write_text(json.dumps({'files':[{'stored_name':'input.pdf','section':'company'}]}));saved=tmp_path/'company_profile.json';saved.write_text('previous')
    with patch('company_profile_extract.call_provider',side_effect=RuntimeError('provider failed')):
        with pytest.raises(RuntimeError):extract_job(tmp_path)
    assert saved.read_text()=='previous';assert not (tmp_path/'result.json').exists()


@pytest.mark.skipif(not os.environ.get('COMPANY_TESSDATA'),reason='Local English Tesseract data required')
@pytest.mark.parametrize('header',[False,True])
def test_scanned_and_mixed_pages(tmp_path,header):
    with pymupdf.open() as source:
        page=source.new_page();page.insert_text((45,90),'Calibration delivery ledger\nOrder REF-721 completed\nCompany workshop equipment',fontsize=18)
        bitmap=page.get_pixmap(matrix=pymupdf.Matrix(2,2)).tobytes('png')
    target=tmp_path/'scan.pdf'
    with pymupdf.open() as doc:
        page=doc.new_page();page.insert_image(pymupdf.Rect(0,40,595,842),stream=bitmap)
        if header:page.insert_text((30,25),'Company records - scanned attachment')
        doc.save(target)
    docs,timing,_=ingest([{'path':str(target),'section':'experience'}])
    assert timing['ocr_pages']==1;assert 'REF-721' in docs[0]['pages'][0]['text'];assert docs[0]['pages'][0]['method']=='ocr'


def test_repeated_identity_citations_and_qualified_counts():
    raw=company();raw['identity']['entity_type']='LLP';raw['resources']['employee_count']=35;raw['experience']['stated_business_years']=5
    text='Example Industrial LLP\nLegal constitution: LLP\nEmployee count: 35 - assumed\nYears in business: 5 years - assumed'
    pages=[{'document_id':doc,'pages':[{'page':1,'text':text}]} for doc in ['a','b']]
    raw['evidence']=[{'path':path,'document_id':'a','page':1,'quote':quote} for path,quote in [('resources.employee_count','Employee count: 35'),('experience.stated_business_years','Years in business: 5 years')]]
    p=normalize_company(raw,pages,raw)
    assert p['identity']['legal_name']=='Example Industrial LLP';assert p['identity']['entity_type']=='LLP'
    assert p['resources']['employee_count'] is None and p['experience']['stated_business_years'] is None
    for path in ['resources.employee_count','experience.stated_business_years']:
        assert p['provenance'][path]['basis']=='unknown';assert any(i['path']==path and 'assumed' in i['message'] for i in p['issues'])
    p=normalize_company(raw,pages,raw,manual_paths=['resources.employee_count','experience.stated_business_years'],reviewed=True)
    assert p['resources']['employee_count']==35 and p['experience']['stated_business_years']==5
    assert p['provenance']['resources.employee_count']['basis']=='self_declared'
    misleading=[{'document_id':'a','pages':[{'page':1,'text':'Example Industrial LLP\nLegal constitution: LLPish'}]}]
    assert normalize_company(raw,misleading,raw)['identity']['entity_type']==''


def financial_record(year,amount,doc='a'):
    quote=f'Annual turnover FY {year} INR {amount}'
    return {'kind':'turnover','amount_raw':amount,'currency':'INR','financial_year':year,'owner':'Example Industrial LLP','evidence':[{'document_id':doc,'page':1,'quote':quote}]},quote


def test_reordered_and_merged_records_keep_correct_provenance():
    raw=company();first,text1=financial_record('2023-24','2 lakh');second,text2=financial_record('2024-25','3 lakh','b')
    raw['financials']=[first,second];pages=[{'document_id':doc,'pages':[{'page':1,'text':'Example Industrial LLP\n'+text}]} for doc,text in [('a',text1),('b',text2)]]
    reordered=company();reordered['financials']=[second,first]
    p=normalize_company(reordered,pages,raw)
    assert all(p['provenance'][f'financials.{i}']['basis']=='document_supported' for i in range(2))
    assert p['provenance']['financials.0']['evidence'][0]['document_id']=='b'
    raw['financials']=[first,first,second];p=normalize_company(raw,pages,raw)
    assert len(p['financials'])==2
    assert p['financials'][1]['period']=='2024-25';assert p['provenance']['financials.1']['evidence'][0]['document_id']=='b'
    assert 'financials.2' not in p['provenance']


def test_fy_and_review_input_paths_survive_unknown_currency_dedup():
    raw=company();record={'kind':'turnover','amount_raw':'I2,00,000','financial_year':'2023-24','owner':'Example Industrial LLP'}
    raw['financials']=[record,record,{**record,'financial_year':'2024-25','amount_raw':'I3,00,000'}]
    p=normalize_company(raw,[],raw)
    assert len(p['financials'])==2;assert p['financials'][1]['period']=='2024-25';assert p['financials'][1]['value'] is None
    assert any(i.get('input_path')=='financials.2' and i['path']=='financials.1' for i in p['issues'])


def test_noncontiguous_completion_evidence_remains_unknown():
    raw=company();raw['experience']['projects']=[{'reference':'P-01','title':'Pump installation','owner':'Example Industrial LLP','status':'completed','evidence':[{'document_id':'a','page':1,'quote':'P-01 ... Pump installation completed'}]}]
    pages=[{'document_id':'a','pages':[{'page':1,'text':'Example Industrial LLP\nP-01 Pump installation completed'}]}]
    p=normalize_company(raw,pages,raw);assert not p['experience']['projects'][0]['usable'];assert p['experience']['projects'][0]['status']=='unknown'


def test_networth_row_recovery_is_an_unassigned_review_candidate():
    raw=company();pages=[{'document_id':'a','pages':[{'page':1,'text':'Example Industrial LLP\nNet worth: INR 45.3 crore - not certified'}]}]
    draft=recover_explicit_net_worth([raw],pages)[0];assert len(draft['financials'])==1
    record=draft['financials'][0];assert record['kind']=='net_worth';assert record['amount_raw']=='INR 45.3 crore';assert record['owner']==''
    p=normalize_company(draft,pages,draft);assert not p['financials'][0]['usable'];assert p['financials'][0]['value'] is None
    assert not projection(p)['financial_capacity']
    assert len(recover_explicit_net_worth([draft],pages)[0]['financials'])==1
    other=company();other['identity']['legal_name']='Other Company'
    pages[0]['pages'][0]['text']+='\nOther Company'
    assert not recover_explicit_net_worth([raw,other],pages)[0]['financials']


def test_document_supported_recognition_projects_only_positive_reviewed_flags():
    raw=company();startup='DPIIT Startup recognized DIPP12345';msme='Udyam registration UDYAM-MH-01-1234567 Small enterprise'
    raw['recognition']['startup'].update(status='yes',number='DIPP12345',evidence=[{'document_id':'a','page':1,'quote':startup}])
    raw['recognition']['msme'].update(status='yes',number='UDYAM-MH-01-1234567',category='Small',evidence=[{'document_id':'a','page':1,'quote':msme}])
    pages=[{'document_id':'a','pages':[{'page':1,'text':'Example Industrial LLP\n'+startup+'\n'+msme}]}]
    draft=projection(normalize_company(raw,pages,raw));assert 'is_startup' not in draft and 'is_mse' not in draft
    published=projection(normalize_company(raw,pages,raw,reviewed=True));assert published['is_startup'] is True and published['is_mse'] is True
    raw['recognition']['msme']['category']='Medium'
    published=projection(normalize_company(raw,pages,raw,reviewed=True));assert 'is_mse' not in published
    assert 'is_startup' not in projection(normalize_company(raw,reviewed=True))


def test_date_and_amount_normalization_remain_separate():
    assert money('45.3 crore','INR')[0]==453000000;assert money('5 lakh','INR')[0]==500000
    assert normalized_date('15-01-2025')=='2025-01-15';assert normalized_date('2025-01-08')=='2025-01-08'
    with pytest.raises(ValueError):normalized_date('01-08-2025')


def test_skipped_credential_status_is_not_published_as_held():
    raw=company();raw['credentials']=[{'name':'ISO 9001','holder':'Example Industrial LLP','status':'held'}]
    p=normalize_company(raw,skipped=['credentials.0.status'],reviewed=True)
    assert p['credentials'][0]['status']=='unknown' and not p['credentials'][0]['usable']
    assert p['provenance']['credentials.0']['review']=='skipped';assert projection(p)['certifications']==''
