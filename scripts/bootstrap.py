"""Windows setup only. Installs isolated dependencies, never starts application jobs."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import venv
import zipfile

ROOT=Path(__file__).resolve().parents[1]
LOCAL=ROOT/'.local'
NODE_VERSION='22.23.5'
NODE_SHA='4a191082e9706866830379d577d2cc8a50c776fcd9436a8d061b063ed0d9a0e3'
TESS_REV='87416418657359cb625c412a48b6e1d6d41c29bd'
TESS_SHA='7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'

def run(args, *, cwd=ROOT, env=None):
    print('Running: '+str(args[0])+' '+ ' '.join(map(str,args[1:])),flush=True)
    subprocess.run(list(map(str,args)),cwd=cwd,env=env,check=True)

def download(url, target, sha):
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest()==sha:return
    partial=target.with_suffix(target.suffix+'.partial')
    print('Downloading '+url,flush=True)
    req=urllib.request.Request(url,headers={'User-Agent':'TenderCrawl-Windows-Setup'})
    with urllib.request.urlopen(req,timeout=120) as response, partial.open('wb') as output:
        shutil.copyfileobj(response,output)
    if hashlib.sha256(partial.read_bytes()).hexdigest()!=sha:
        raise RuntimeError('SHA-256 mismatch for '+target.name+'; setup stopped')
    partial.replace(target)

def prepare():
    # Keep engines in their existing source locations and copy unchanged scripts to writable ROOT.
    app=ROOT/'runtime/integration/app'
    app.mkdir(parents=True,exist_ok=True)
    names=['tender_scrapper.py','pdf_scrapper.py','eligibility_matcher.py','exemption_detector.py',
           'gem_bid_parser.py','gem_corrigendum.py','gail_matcher.py','scheduler.py','company_profile.py',
           'company_profile_extract.py','dashboard.py','bihar_scraper.py','tcil_scraper.py']
    for name in names:shutil.copy2(ROOT/name,app/name)
    if not (app/'matching_policy.json').exists():shutil.copy2(ROOT/'matching_policy.json',app/'matching_policy.json')
    if not (app/'scheduler_config.json').exists():shutil.copy2(ROOT/'config/scheduler_config.example.json',app/'scheduler_config.json')
    return app

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skip-semantic',action='store_true',help='Use the existing optional-library fallback; install semantic dependencies later by rerunning without this flag')
    parser.add_argument('--download-model',action='store_true',help='Download/load the existing optional MiniLM model now (free download, no tender matching)')
    args=parser.parse_args()
    if os.name!='nt' or sys.version_info[:2]!=(3,12) or sys.maxsize<2**32:
        raise SystemExit('Use Windows x64 and Python 3.12: py -3.12 -B scripts/bootstrap.py')
    LOCAL.mkdir(exist_ok=True)
    cache=LOCAL/'downloads'
    node_folder=LOCAL/'tools'/('node-v'+NODE_VERSION+'-win-x64')
    node=node_folder/'node.exe'
    if not node.exists():
        archive=cache/(node_folder.name+'.zip')
        download('https://nodejs.org/dist/v'+NODE_VERSION+'/'+archive.name,archive,NODE_SHA)
        with zipfile.ZipFile(archive) as z:z.extractall(LOCAL/'tools')
    interpreters={}
    for name,requirement in [('company','requirements-onboarding.txt'),('app','requirements-app.txt'),('gail','requirements-gail.txt')]:
        folder=LOCAL/'venvs'/name
        python=folder/'Scripts/python.exe'
        if not python.exists():
            print('Creating isolated '+name+' Python environment',flush=True)
            venv.EnvBuilder(with_pip=True).create(folder)
        run([python,'-m','pip','install','--disable-pip-version-check','-r',ROOT/requirement])
        interpreters[name]=str(python)
    if not args.skip_semantic:
        run([interpreters['app'],'-m','pip','install','--disable-pip-version-check','-r',ROOT/'requirements-semantic.txt'])
    env={**os.environ,'PATH':str(node_folder)+os.pathsep+os.environ.get('PATH',''),
         'PLAYWRIGHT_BROWSERS_PATH':str(LOCAL/'browsers'),'HF_HOME':str(LOCAL/'huggingface'),
         'PYTHONUTF8':'1','PYTHONDONTWRITEBYTECODE':'1'}
    run([interpreters['app'],'-m','playwright','install','chromium'],env=env)
    # This is the exact English traineddata asset used by the original company worker.
    download('https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/'+TESS_REV+'/eng.traineddata',LOCAL/'tessdata/eng.traineddata',TESS_SHA)
    if args.download_model:
        if args.skip_semantic:raise SystemExit('--download-model requires semantic dependencies')
        run([interpreters['app'],'-c','from sentence_transformers import SentenceTransformer; SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")'],env=env)
    private=LOCAL/'company.env'
    if not private.exists():shutil.copy2(ROOT/'config/company.env.example',private)
    settings={'nodeFolder':str(node_folder),'companyPython':interpreters['company'],'appPython':interpreters['app'],
              'gailPython':interpreters['gail'],'envFile':str(private),'tessdata':str(LOCAL/'tessdata'),
              'browsers':str(LOCAL/'browsers'),'hfHome':str(LOCAL/'huggingface')}
    # Existing API-key files, profiles, assessments and crawler outputs are never seeded/replaced.
    settings_file=LOCAL/'settings.json'
    settings_file.write_text(json.dumps(settings,indent=2),'utf-8')
    prepare()
    npm_cli=node_folder/'node_modules/npm/bin/npm-cli.js'
    run([node,npm_cli,'ci','--no-audit','--no-fund'],cwd=ROOT/'frontend',env=env)
    run([node,npm_cli,'run','build'],cwd=ROOT/'frontend',env=env)
    tesseract=shutil.which('tesseract')
    if not tesseract:
        for parent in [os.environ.get('ProgramFiles',''),os.environ.get('LOCALAPPDATA','')]:
            candidate=Path(parent)/'Tesseract-OCR/tesseract.exe'
            if candidate.is_file():tesseract=str(candidate);break
    print('Setup complete. Start with .\\Start-Integrated.cmd',flush=True)
    print('Private OpenAI key: edit .local/company.env locally; no API call was made.',flush=True)
    if not tesseract:
        print('GAIL OCR prerequisite missing: install Tesseract OCR separately and add its directory to PATH. Company OCR uses downloaded traineddata.',flush=True)
    (LOCAL/'setup-result.json').write_text(json.dumps({'python':sys.version,'semantic_dependencies':not args.skip_semantic,
        'matching_model_preloaded':args.download_model,'tesseract_executable_present':bool(tesseract),'paid_calls':0},indent=2),'utf-8')

if __name__=='__main__':main()
