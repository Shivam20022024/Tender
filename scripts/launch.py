"""Launch only the local bridge. No extraction, crawler, matching or scheduler is started."""
import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from bootstrap import prepare

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--port',type=int,default=8792)
parser.add_argument('--build',action='store_true')
args=parser.parse_args()
if not 1<=args.port<=65535:raise SystemExit('Port must be 1-65535')
with socket.socket() as probe:
    if probe.connect_ex(('127.0.0.1',args.port))==0:raise SystemExit('Port '+str(args.port)+' is occupied; no process was stopped')
file=ROOT/'.local/settings.json'
if not file.is_file():raise SystemExit('Run Setup-Windows.cmd first')
s=json.loads(file.read_text('utf-8-sig'))
app=prepare()
env={**os.environ,'PORT':str(args.port),'TENDERCRAWL_MODE':'live','TENDERCRAWL_ROOT':str(app),
     'TENDERCRAWL_GAIL_ROOT':str(ROOT/'Gail_crawler/Gail_crawler2'),'COMPANY_PYTHON':s['companyPython'],
     'TENDERCRAWL_PYTHON':s['appPython'],'TENDERCRAWL_GAIL_PYTHON':s['gailPython'],
     'COMPANY_ENV_FILE':s['envFile'],'COMPANY_TESSDATA':s['tessdata'],'TESSDATA_PREFIX':s['tessdata'],
     'PLAYWRIGHT_BROWSERS_PATH':s['browsers'],'HF_HOME':s['hfHome'],
     'PYTHONUTF8':'1','PYTHONIOENCODING':'utf-8','PYTHONDONTWRITEBYTECODE':'1',
     'PATH':s['nodeFolder']+os.pathsep+os.environ.get('PATH','')}
for parent in [os.environ.get('ProgramFiles',''),os.environ.get('LOCALAPPDATA','')]:
    candidate=Path(parent)/'Tesseract-OCR'
    if (candidate/'tesseract.exe').is_file():env['PATH']=str(candidate)+os.pathsep+env['PATH']
frontend=ROOT/'frontend'
if args.build or not (frontend/'dist/index.html').is_file():
    subprocess.run([str(Path(s['nodeFolder'])/'node.exe'),str(Path(s['nodeFolder'])/'node_modules/npm/bin/npm-cli.js'),'run','build'],cwd=frontend,env=env,check=True)
print('Open http://127.0.0.1:'+str(args.port)+'/profile',flush=True)
try:
    process=subprocess.Popen([str(Path(s['nodeFolder'])/'node.exe'),'node_modules/tsx/dist/cli.mjs','server/index.ts','--static'],cwd=frontend,env=env)
    raise SystemExit(process.wait())
except KeyboardInterrupt:
    # Existing engine jobs are detached by the unchanged bridge; do not silently kill them.
    print('Local launcher interrupted. Check any detached job status separately.',flush=True)
