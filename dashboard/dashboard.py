#!/usr/bin/env python3
import json, os, re, secrets, subprocess, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parent.parent
PORT=int(os.environ.get('DASHBOARD_PORT','8096'))
HOST=f'127.0.0.1:{PORT}'
TOKEN=secrets.token_urlsafe(32)
REPO='shiivu18/gitops-library-management'
K=['kubectl','--context','kind-gitops-demo']
GH=['gh']
LOCK=threading.Lock(); STATE={'busy':False,'logs':[],'target':None,'recovery':None,'phase':'idle','error':None}
MARK='<h2 style="text-align:center;color:green">Version 2.0 - GitOps Deployment</h2>'
def cmd(args):
    p=subprocess.run(args,cwd=ROOT,text=True,capture_output=True,timeout=20)
    if p.returncode: raise RuntimeError((p.stderr or p.stdout or 'Command failed').strip())
    return p.stdout.strip()
def js(args): return json.loads(cmd(args))
def safe(args):
    try:return js(args)
    except Exception as e:return {'error':str(e)}
def log(s):
    with LOCK: STATE['logs']=(STATE['logs']+[time.strftime('%H:%M:%S')+'  '+s])[-100:]
def execute(args):
    log('$ '+' '.join(args)); out=cmd(args)
    if out:log(out)
    return out
def collect():
    commands={'runs':GH+['run','list','-R',REPO,'--branch','main','--event','push','--workflow','ci.yml','--limit','8','--json','databaseId,displayTitle,status,conclusion,headSha,url'], 'argo':K+['-n','argocd','get','application','library-dev','-o','json'], 'deploy':K+['-n','library-dev','get','deployment','library','-o','json'], 'pods':K+['-n','library-dev','get','pods','-l','app=library','-o','json']}
    with ThreadPoolExecutor(max_workers=4) as ex:d=dict(zip(commands,ex.map(safe,commands.values())))
    with LOCK:d['control']=json.loads(json.dumps(STATE))
    runs=d['runs'] if isinstance(d['runs'],list) else []
    target=d['control']['target']; run=next((r for r in runs if r['headSha']==target),None) if target else (runs[0] if runs else None)
    d['run']=run; d['jobs']=safe(GH+['run','view',str(run['databaseId']),'-R',REPO,'--json','jobs']) if run else {}
    return d
def ready(d):
    dep=d['deploy']; spec=dep.get('spec',{}); st=dep.get('status',{}); a=d['argo'].get('status',{})
    image=spec.get('template',{}).get('spec',{}).get('containers',[{}])[0].get('image','')
    run=d['run']
    return bool(run and run['conclusion']=='success' and image.endswith(':'+run['headSha']) and a.get('sync',{}).get('status')=='Synced' and a.get('health',{}).get('status')=='Healthy' and st.get('observedGeneration')==dep.get('metadata',{}).get('generation') and st.get('readyReplicas',0)==spec.get('replicas',1) and st.get('updatedReplicas',0)==spec.get('replicas',1))
def action(name):
    try:
        d=collect()
        runs=d['runs']
        if not isinstance(runs,list) or not runs:raise RuntimeError('Cannot verify GitHub Actions history. Check gh authentication and internet.')
        if runs[0].get('status')!='completed':raise RuntimeError('Latest CI is still running. Wait before starting another experiment.')
        if name=='heal' and not ready(d):raise RuntimeError('Self-healing requires the latest deployment to be synced and healthy.')
        if name=='heal':
            pods=d['pods'].get('items',[])
            if len(pods)!=1 or not all(c.get('ready') for c in pods[0]['status'].get('containerStatuses',[]) or [{}]):raise RuntimeError('Expected exactly one ready library pod.')
            old=pods[0]['metadata']['name']
            with LOCK:STATE['recovery']=old
            execute(K+['-n','library-dev','delete','pod',old,'--wait=false']);log('Waiting for Kubernetes replacement; observe the recovery panel.')
        else:
            if cmd(['git','branch','--show-current'])!='main':raise RuntimeError('Switch to main first.')
            if cmd(['git','status','--porcelain','--untracked-files=no']):raise RuntimeError('Tracked changes exist. Commit or restore them yourself first.')
            remote=cmd(['git','remote','get-url','origin'])
            if remote.rstrip('/').removesuffix('.git') not in ('https://github.com/'+REPO,'git@github.com:'+REPO,'ssh://git@github.com/'+REPO):raise RuntimeError('Unexpected Git origin.')
            execute(['git','pull','--ff-only','origin','main'])
            with LOCK:STATE['phase']='editing'
            if cmd(['git','status','--porcelain','--untracked-files=no']):raise RuntimeError('Tracked changes exist after pull.')
            p=ROOT/'app/templates/index.html'; old=p.read_text(); new=old
            if name=='start': name='rollback' if MARK in old else 'deploy'
            if name=='deploy':
                if MARK in old:raise RuntimeError('Version 2.0 is already in source. Use rollback first.')
                if '</body>' not in old:raise RuntimeError('Missing closing body tag.')
                new=old.replace('</body>',MARK+'</body>',1)
            else:
                if MARK not in old:raise RuntimeError('Version 2.0 marker not found; no changes made.')
                new=old.replace(MARK,'',1)
            p.write_text(new)
            execute(['git','add','--','app/templates/index.html']);execute(['git','commit','-m','Demo: deploy Version 2.0' if name=='deploy' else 'Demo: restore Version 1.0'])
            sha=cmd(['git','rev-parse','HEAD'])
            with LOCK:STATE['target']=sha;STATE['recovery']=None;STATE['phase']='pushing'
            execute(['git','push','origin','main']);log('Awaiting GitHub Actions and ArgoCD automatic reconciliation.')
            with LOCK:STATE['phase']='tracking'
    except Exception as e:
        log('ERROR: '+str(e))
        with LOCK:STATE['error']=str(e);STATE['phase']='failed'
    finally:
        with LOCK:STATE['busy']=False
CACHE={}; CACHE_LOCK=threading.Lock(); WAKE=threading.Event()
def monitor():
    while True:
        try:
            d=collect()
            with CACHE_LOCK:CACHE.update(d);CACHE['sampleTime']=time.strftime('%H:%M:%S');CACHE['collectorError']=None
        except Exception as e:
            with CACHE_LOCK:CACHE['collectorError']=str(e)
        WAKE.wait(4);WAKE.clear()
def snapshot():
    with CACHE_LOCK:d=dict(CACHE)
    with LOCK:d['control']=json.loads(json.dumps(STATE))
    return d
class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.0'
    def send(self,data,typ='application/json',code=200):
        if isinstance(data,dict):data=json.dumps(data).encode()
        self.send_response(code);self.send_header('Content-Type',typ);self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(data)));self.send_header('Connection','close');self.end_headers();self.wfile.write(data);self.wfile.flush();self.close_connection=True
    def valid(self):return self.headers.get('Host') in (HOST,f'localhost:{PORT}')
    def do_GET(self):
        if not self.valid():self.send_error(403);return
        path=urlsplit(self.path).path
        if path=='/api/status':self.send(snapshot())
        elif path=='/api/health':self.send({'ok':True,'port':PORT,'sampleReady':bool(CACHE.get('sampleTime'))})
        elif path=='/api/refresh':WAKE.set();self.send({'accepted':True})
        elif path=='/':self.send((ROOT/'dashboard/templates/dashboard.html').read_text().replace('__TOKEN__',TOKEN).encode(),'text/html; charset=utf-8')
        elif path in ('/static/style.css','/static/dashboard.js'):self.send((ROOT/'dashboard'/path.lstrip('/')).read_bytes(),'text/css' if path.endswith('css') else 'application/javascript')
        elif path=='/favicon.ico':self.send(b'',code=204)
        else:self.send_error(404)
    def do_POST(self):
        if not self.valid() or self.headers.get('X-Demo-Token')!=TOKEN or self.headers.get('Origin') not in ('http://'+HOST,f'http://localhost:{PORT}'):
            self.send_error(403);return
        name=urlsplit(self.path).path.removeprefix('/api/')
        if name not in ('start','deploy','rollback','heal','reset','track'):self.send_error(404);return
        with LOCK:
            if STATE['busy']:result=({'error':'Operation running'},409)
            else:result=None
            if result is None:
                if name=='track':
                    with CACHE_LOCK:runs=CACHE.get('runs',[])
                    if not isinstance(runs,list) or not runs:result=({'error':'No CI history yet'},409)
                    else:
                        STATE.update(target=runs[0]['headSha'],recovery=None,phase='tracking',error=None,logs=[]);result=({'accepted':True},200)
                elif name=='reset':
                    STATE.update(target=None,recovery=None,phase='idle',error=None,logs=[]);result=({'accepted':True},200)
                else:
                    STATE['busy']=True;STATE['error']=None
                    if name!='heal':STATE['phase']='preparing';STATE['target']=None;STATE['recovery']=None
        if result is not None:self.send(result[0],code=result[1]);return
        threading.Thread(target=action,args=(name,),daemon=True).start();self.send({'accepted':True},code=202)
if __name__=='__main__':
    threading.Thread(target=monitor,daemon=True).start()
    server=ThreadingHTTPServer(('127.0.0.1',PORT),Handler);print(f'Control Center: http://127.0.0.1:{PORT}/',flush=True);server.serve_forever()
