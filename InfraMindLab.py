"""InfraMind AI | Munavath Vijay. Local v3 companion. Run with .venv/bin/python InfraMindLab.py"""
from pathlib import Path
import json,sqlite3,hashlib,datetime as dt,re,time,sys,secrets,os
from contextlib import closing
import httpx
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import HTMLResponse,JSONResponse
from fastapi.middleware.trustedhost import TrustedHostMiddleware

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'backend/data'
DB=DATA/'incidents.db'
LAB=DATA/'inframind-lab.sqlite3'
URL='https://api.hindsight.ai/v1/default/banks/inframind-incidents/memories'
app=FastAPI(openapi_url=None,docs_url=None,redoc_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost'])
TOKEN=secrets.token_urlsafe(24)
CHECKS={
 'Unknown':'Check the failing request, service logs and the last deployment before choosing a fix.',
 'Container stopped':'Check the container state, exit code and whether the stop was intentional.',
 'Pool exhausted':'Check active connections, pool wait time and unreturned connections.',
 'DNS error':'Compare DNS answers from the monitor and service network.',
 'TLS error':'Check certificate dates, hostname and chain.',
 'HTTP 503':'Check gateway logs, upstream health and dependency saturation.',
 'Timeout':'Compare network latency, queue depth and service logs.',
 'Connection refused':'Check the listening port and container state.'}
ACTIONS=['Restart service','Fix connection leak','Correct DNS','Renew certificate','Restore configuration','Roll back deployment','Restore dependency','Adjust capacity']
RESULTS=['Worked','Failed','Made worse']

def need(ok,msg):
    if not ok:raise HTTPException(400,msg)

def init():
    LAB.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(LAB)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS attempts(
        doc TEXT PRIMARY KEY,event TEXT,mid TEXT,env TEXT,signal TEXT,action TEXT,
        outcome TEXT,note TEXT,synced INTEGER,created TEXT)""")

def read(sql,args=(),source=None):
    with closing(sqlite3.connect((source or LAB).as_uri()+'?mode=ro',uri=True)) as c:
        c.row_factory=sqlite3.Row
        return [dict(r) for r in c.execute(sql,args)]

def stamp(t):
    d=dt.datetime.fromisoformat(t.replace('Z','+00:00'))
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)

def timeline():
    return read("""SELECT i.id,i.service,i.monitor_id,i.environment,i.state,i.event_time,i.synced,r.cause,r.solution
    FROM incidents i LEFT JOIN resolutions r ON r.incident_id=i.id
    ORDER BY julianday(i.event_time) DESC LIMIT 2000""",source=DB)

def scope(e):
    return f"inframind-{e['environment']}-{e['monitor_id']}"

def recovery(e,items):
    start=stamp(e['event_time'])
    if any(scope(r)==scope(e) and r['id']!=e['id'] and stamp(r['event_time'])==start for r in items):return None
    later=sorted((r for r in items if scope(r)==scope(e) and stamp(r['event_time'])>start),key=lambda r:stamp(r['event_time']))
    if not later or later[0]['service']!=e['service'] or later[0]['state']!='UP':return None
    end=stamp(later[0]['event_time'])
    if any(r['state']!='UP' and stamp(r['event_time'])==end for r in later):return None
    return round((end-start).total_seconds(),3)

def case(i):
    rows=timeline()
    e=next((r for r in rows if r['id']==i and r['state']=='DOWN'),None)
    need(e,'Select a DOWN event from the latest 2,000 transitions.')
    items=[r for r in rows if scope(r)==scope(e)]
    return e,items,recovery(e,items)

import os
def cloud(payload, recall=False):
    if os.getenv('INFRAMIND_MODE') == 'demo':
        from backend.local_memory import local_memory
        return local_memory(payload, recall)
    try:
        key=(ROOT/'backend/.hindsight-key').read_text().strip()
        r=httpx.post(URL+('/recall' if recall else ''),json=payload,timeout=15,trust_env=False,
            headers={'Authorization':'Bearer '+key})
        r.raise_for_status()
        data=r.json()
        if not isinstance(data,dict) or not data:raise HTTPException(502,'Unexpected cloud response')
        if data.get('success') is False:raise HTTPException(502,'Cloud write declined')
        return data
    except httpx.HTTPStatusError as ex:raise HTTPException(502,'Hindsight HTTP '+str(ex.response.status_code))
    except (OSError,httpx.HTTPError,ValueError):raise HTTPException(502,'Check Hindsight key and network')

def push(a):
    text=f"InfraMind event {a['event']}. Observed evidence: {a['signal']}. Operator tried {a['action']}. Outcome: {a['outcome']}. {a['note']}"
    cloud({'items':[{'document_id':a['doc'],'content':text,'tags':[f"inframind-{a['env']}-{a['mid']}","im-repair-v1"]}]})
    with closing(sqlite3.connect(LAB)) as c,c:
        c.execute('UPDATE attempts SET synced=1 WHERE doc=? AND note=? AND outcome=? AND created=?',(a['doc'],a['note'],a['outcome'],a['created']))

def audit(facts,rows):
    flags=[]
    for f in facts:
        text=f.get('text') or ''
        doc=f.get('document_id')
        for r in rows:
            t=r['event_time'].replace(' ','T')
            linked=doc=='event-'+r['id'] or t in text.replace(' ','T') or r['event_time'] in text
            opposite='DOWN' if r['state']=='UP' else 'UP'
            if linked and re.search(r'\b'+opposite+r'\b',text):
                kind="Mixed timeline" if re.search(r"\b"+r['state']+r"\b",text) else "Possible conflict"
                flags.append(f"{kind} · {r['event_time']} · SQLite {r['state']} · {str(doc or 'unlinked')[:55]} · {text[:180]}")
    return sorted(set(flags))

def evaluate(signal,attempts,docs,target=None):
    groups={}
    for a in attempts:
        if not a['synced'] or a['doc'] not in docs or a['event']==target or a['signal']!=signal:continue
        counts=groups.setdefault(a['action'],[0,0,0])
        counts[RESULTS.index(a['outcome'])]+=1
    good=[];bad=[]
    for name,(w,f,h) in groups.items():
        n=w+f+h
        entry={'action':name,'worked':w,'failed':f,'harm':h,'n':n,'rank':round((w+1)/(n+2),4)}
        if h or f>=w:bad.append(entry)
        elif signal!='Unknown':good.append(entry)
    good.sort(key=lambda a:(-a['rank'],-a['n'],a['action']))
    return dict(check=CHECKS[signal],options=good,avoid=bad)

@app.middleware('http')
async def secure(req:Request,nxt):
    if req.method=='POST' and (req.headers.get('origin')!='http://'+req.headers['host'] or req.headers.get('x-lab')!=TOKEN):
        return JSONResponse({'detail':'Reopen the local lab page.'},403)
    res=await nxt(req)
    res.headers['Cache-Control']='no-store'
    res.headers['X-Frame-Options']='DENY'
    res.headers['Referrer-Policy']='no-referrer'
    return res

@app.get('/events')
def events():
    return {'events':[r for r in timeline() if r['state']=='DOWN'],'signals':list(CHECKS),'actions':ACTIONS,'results':RESULTS,
        'pending':read('SELECT COUNT(*) AS n FROM attempts WHERE synced=0')[0]['n']}

from threading import RLock
from functools import wraps
lock=RLock()
def serial(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        with lock:return fn(*args,**kwargs)
    return wrapped

def mapping(e):
    pair=(e.get('cause') or '',e.get('solution') or '')
    if e['environment']=='demo' and pair==('The demo Nginx Docker container was deliberately stopped during controlled failure testing.','Restarted the inframind-demo Docker container and verified service recovery through Uptime Kuma.'):
        return 'Container stopped','Restart service'
    for signal in CHECKS:
        if signal=='Unknown':continue
        for action in ACTIONS:
            if pair==(signal,action):return signal,action

def sync(rows):
    added=0
    with closing(sqlite3.connect(LAB,timeout=10)) as c,c:
        c.execute('BEGIN IMMEDIATE')
        for e in rows:
            if e['state']!='DOWN' or not e.get('solution'):continue
            pair=mapping(e)
            if not pair or recovery(e,rows) is None:continue
            signal,action=pair
            if c.execute('SELECT 1 FROM attempts WHERE event=? AND action=?',(e['id'],action)).fetchone():continue
            doc='im-fix-'+hashlib.sha256(json.dumps([scope(e),e['id'],action]).encode()).hexdigest()[:32]
            c.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)',(doc,e['id'],str(e['monitor_id']),e['environment'],signal,action,'Worked','Dashboard import · recovery confirmed',0,dt.datetime.now(dt.timezone.utc).isoformat()))
            added+=1
    return added

@app.post('/record')
@serial
def record(p:dict):
    e,rows,duration=case(p.get('id'))
    s,a,o,n=[p.get(k) for k in ['signal','action','outcome','note']]
    need(s in CHECKS and a in ACTIONS and o in RESULTS and isinstance(n,str) and 5<=len(n.strip())<=300,'Check the evidence, action and note.')
    need(o!='Worked' or duration is not None,'A recovery must be recorded before marking a repair successful.')
    need(not re.search(r'(?i)hsk_|bearer\s|password\s*[:=]|api[_ -]?key\s*[:=]|https?://',n),'Remove URLs and credentials from the note.')
    doc='im-fix-'+hashlib.sha256(json.dumps([scope(e),e['id'],a]).encode()).hexdigest()[:32]
    prior=read('SELECT * FROM attempts WHERE doc=?',(doc,))
    if prior:
        old=prior[0]
        if (old['signal'],old['outcome'],old['note'])==(s,o,n.strip()):
            if not old['synced']:push(old)
            return {'message':'Already recorded. No duplicate created.'}
        if old['signal']!=s or (old['outcome']=='Made worse' and o!='Made worse'):
            raise HTTPException(409,'Signal changes and downgrading harmful outcomes require separate review.')
        if old['outcome'] in ('Failed','Made worse') and o=='Worked':
            raise HTTPException(409,'Earlier negative outcome preserved. Record success on a separate recovered outage.')
    with closing(sqlite3.connect(LAB)) as db, db:
        db.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)',
            (doc,e['id'],str(e['monitor_id']),e['environment'],s,a,o,n.strip(),0,dt.datetime.now(dt.timezone.utc).isoformat()))
    push(read('SELECT * FROM attempts WHERE doc=?',(doc,))[0])
    return {'message':'Saved locally.' if os.getenv('INFRAMIND_MODE')=='demo' else 'Submitted to Hindsight. Allow time for indexing.'}

@app.post('/retry')
@serial
def retry():
    pending=read('SELECT * FROM attempts WHERE synced=0 LIMIT 5')
    ok=0
    for a in pending:
        try:push(a)
        except HTTPException:continue
        ok+=1
    return {'message':f'Submitted {ok} of {len(pending)} queued outcomes. Refresh to check pending writes.'}

def recall(params):
    data=cloud(params,True)
    facts=data.get('results') if isinstance(data,dict) else None
    if not isinstance(facts,list) or any(not isinstance(f,dict) or not isinstance(f.get('text'),str) or not isinstance(f.get('document_id'),(str,type(None))) for f in facts):
        raise HTTPException(502,'Unexpected recall data')
    return facts

@app.post('/review')
@serial
def review(p:dict):
    e,rows,seconds=case(p.get('id'))
    s=p.get('signal')
    need(s in CHECKS,'Choose a signal')
    need(p.get('mode','repeat') in ('repeat','replay'),'Choose evaluation mode')
    tag=scope(e)
    start_total=time.perf_counter()
    warning=''
    if p.get('mode')!='replay':
        sync(rows)
        for a in read("SELECT * FROM attempts WHERE synced=0 AND mid=? AND env=? AND note=? LIMIT 5",(str(e['monitor_id']),e['environment'],'Dashboard import · recovery confirmed')):
            try:push(a)
            except HTTPException:
                warning='Dashboard import pending. Use Retry pending writes.'
                break
    records=read('SELECT * FROM attempts WHERE mid=? AND env=?',(str(e['monitor_id']),e['environment']))
    times={r['id']:stamp(r['event_time']) for r in rows if r['state']=='DOWN'}
    replay=p.get('mode')=='replay'
    candidates=[a for a in records if a['event'] in times and (not replay or (times[a['event']]<times[e['id']] and stamp(a['created'])<times[e['id']]))]
    start=time.perf_counter()
    baseline=evaluate(s,[],set())
    base_ms=(time.perf_counter()-start)*1000
    start=time.perf_counter()
    params={'query':f"Service monitor {e['monitor_id']} {s}. Which repairs worked, failed or caused harm? Include status transitions.",
        'tags':[tag],'tags_match':'any_strict','budget':'mid'}
    try:
        facts=recall(params)
        fixes=recall(dict(params,tags=[tag,'im-repair-v1'],tags_match='all_strict')) if records else []
    except HTTPException as exc:
        facts,fixes=[],[]
        warning=str(exc.detail)+' · Local checks only. Cloud evidence unavailable.'
    # A clean excerpt cannot override a conflict in another excerpt of the same repair.
    rejected={f.get('document_id') for f in facts+fixes if audit([f],rows)}
    docs={f['document_id'] for f in fixes if f.get('document_id') and f['text'].strip()}-rejected
    cutoff=times[e['id']] if replay else dt.datetime.now(dt.timezone.utc)
    reasons=[]
    seen=set()
    byid={r['id']:r for r in rows}
    eligible=[]
    blocked=set()
    for a in candidates:
        if a['signal']!=s:continue
        src=byid[a['event']]
        key=(a['event'],a['action'])
        if key in seen:
            blocked.add(a['action'])
            reasons.append('Duplicate event and action. Review evidence.')
            continue
        seen.add(key)
        reason=''
        when=times[a['event']]
        seconds_up=recovery(src,rows) if a['outcome']=='Worked' else None
        if src['service']!=e['service']:reason='Service name changed'
        elif a.get('note')=='Dashboard import · recovery confirmed' and mapping(src)!=(s,a['action']):reason='Dashboard resolution changed'
        elif a['outcome']=='Worked':
            if seconds_up is None:reason='Missing or ambiguous recovery'
            elif when+dt.timedelta(seconds=seconds_up)>=cutoff:reason='Recovery outside evaluation period'
            elif stamp(a['created'])>=cutoff:reason='Outcome outside evaluation period'
            elif cutoff-when>dt.timedelta(days=90):reason='Success older than 90 days'
        if not reason:
            if not a['synced']:reason='Local write pending'
            elif a['doc'] in rejected:reason='Conflicting repair excerpt'
            elif a['doc'] not in docs:reason='No matching cloud document returned'
        if reason:
            reasons.append(f"{a['action']} · {a['event']} · {reason}")
            if a['outcome']!='Worked':blocked.add(a['action'])
            continue
        if a['outcome']!='Worked' and (not a['synced'] or a['doc'] not in docs):blocked.add(a['action'])
        if a['synced'] and a['doc'] in docs:eligible.append(a)
    ranked=evaluate(s,eligible,docs)
    ranked['options']=[x for x in ranked['options'] if x['action'] not in blocked]
    for x in ranked['options'][:]:
        if x['failed'] or x['action'] in blocked:
            ranked['options'].remove(x)
            ranked['avoid'].append(x)
    if blocked:warning+=' Missing negative evidence or duplicate blocks '+', '.join(sorted(blocked))+'.'
    if not replay and any(a['signal']==s and a['event'] not in times and a['outcome']!='Worked' for a in records):
        ranked['options']=[]
        warning+=' Negative outcome outside available timeline. Check archived events.'
    proof=[f"{times[a['event']].isoformat()} · {a['event']} · {a['action']} · {a['outcome']}" for a in eligible]
    elapsed=(time.perf_counter()-start_total)*1000
    return dict(event=e,seconds=seconds,baseline=baseline,ranked=ranked,flags=[] if replay else audit(facts+fixes,rows),
        ms=[round(base_ms,4),round(elapsed,1)],facts=len(facts),linked=len(eligible),proof=proof,warning=warning,excluded=reasons,
        outcomes=[] if replay else [a for a in records if a['event']==e['id']],replay=replay)

@app.get('/')
def home():
    return HTMLResponse(PAGE.replace('LAB_NONCE',TOKEN))

PAGE="""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>InfraMind · Memory lab</title>
<style>
*{box-sizing:border-box}body{max-width:1150px;margin:auto;padding:28px;background:#0c1420;color:#ecf1fb;font:15px/1.55 system-ui}header,.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}header{justify-content:space-between;border-bottom:1px solid #314255;padding-bottom:16px}b,a,summary{color:#68e6c2}a{text-decoration:none}h1{font-size:clamp(28px,5vw,43px);letter-spacing:-1.6px;line-height:1.1;margin-bottom:12px}h2{font-size:19px;margin-top:0}p,small,label{color:#afbed2}section{margin:16px 0;padding:22px;background:#142134;border:1px solid #293c54;border-radius:17px;overflow-wrap:anywhere}.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}.grid section{margin:0}.accent{border-top:3px solid #56dbb9}.warn{color:#ffb893}button,select,textarea{background:#0c1725;color:#e8edff;border:1px solid #486078;font:inherit;border-radius:9px;padding:11px;max-width:100%}label{flex:1;min-width:180px}select,textarea{display:block;width:100%;margin:6px 0}button,summary{cursor:pointer}button:disabled{opacity:.55}.primary{background:#68e6c2;color:#071a21;border:0;font-weight:700}article{padding:12px 0;border-top:1px solid #31415a;white-space:pre-wrap}#msg{min-height:22px;color:#ffd19f}footer{margin:28px 0;color:#9fb0c6}@media(max-width:720px){.grid{grid-template-columns:1fr}body{padding:16px}}@media print{button,form,header{display:none}body,section{background:white;color:black}p,small,label,b{color:#222}}
</style>
<header><strong>InfraMind <b>AI</b> / Memory lab</strong><a href="http://127.0.0.1:5174">Operations console ↗</a></header>
<h1>What worked last time?</h1><p>Memory review v6 · Positive evidence expires after 90 days. Any matching failure or harmful outcome blocks the action.</p>
<p>Compare the same symptom with and without incident memory. No fixes run automatically.</p>
<section>
<div class=row><label>Recorded failure<select id=event></select></label><button id=refresh>Refresh events</button></div>
<p id=known></p>
<div class=row><label>Observed signal<select id=signal></select></label><label>Evaluation<select id=mode><option value=repeat>Hypothetical next outage</option><option value=replay>Replay this outage</option></select></label></div>
<p id=hint></p><button class=primary id=compare>Compare recommendations</button>
<small> Uses cloud credits. Next-outage comparisons also sync recovered dashboard fixes with exact signal and action labels (up to five pending imports).</small>
</section>
<div role=status id=msg></div>
<div class=grid><section><h2>Without memory</h2><div id=base>Rule-based diagnostic checks</div></section>
<section class=accent><h2>With Hindsight</h2><div id=rank>Verified outcomes retrieved from memory</div></section></div>
<section><h2>Evidence review</h2><div id=audit>Select a failure to compare.</div></section>
<section><h2>Record a repair attempt</h2>
<p>Use only observed outcomes. A harmful rating cannot be downgraded. Use the original signal for corrections. A failed action stays useful even when another repair worked.</p>
<form id=form>
<div class=row><label>Action<select id=action></select></label><label>Observed outcome<select id=outcome></select></label></div>
<label>Evidence note · sent to Hindsight along with the selected signal, event ID, action and outcome. Omit secrets and personal information.
<textarea id=note required minlength=5 maxlength=300 placeholder="What did you try and how did you verify it?"></textarea></label>
<button id=save class=primary>Confirm and save</button></form>
<p id=pending></p><button id=retry>Retry pending writes</button></section>
<details><summary>How ranking works</summary><p>Only matching service, environment, signal and locally confirmed documents count. Rank = (worked + 1) / (attempts + 2). This is a sorting rule, not a calibrated probability. Harmful actions and those with failures at least equal to successes are withheld. Unknown symptoms cannot trigger positive recommendations. The local timeline covers the most recent 2,000 transitions. Missing recall results may reflect indexing or retrieval limits.</p></details>
<footer>InfraMind AI · Created by Munavath Vijay · Monitoring by Uptime Kuma · Memory by Hindsight</footer>
<script>
const $=id=>document.getElementById(id),txt=(id,t)=>$(id).textContent=t
function line(id,t,cls=''){let a=document.createElement('article');a.textContent=t;a.className=cls;$(id).append(a)}
let events=[],busy=false
async function call(path,p){
 let r=await fetch(path,p?{method:'POST',headers:{'Content-Type':'application/json','X-Lab':'LAB_NONCE'},body:JSON.stringify(p)}:{})
 if(!r.headers.get('content-type')?.includes('json'))throw Error('Check the local lab Terminal.')
 let data=await r.json();if(!r.ok)throw Error(data.detail||'Request failed');return data
}
function reset(){
 let e=events.find(e=>e.id===$('event').value)
 txt('known',$('mode').value==='replay'?'Replay · selected resolution hidden':e?'Selected record · '+e.environment+' · '+(e.cause||'No operator-confirmed cause')+' / '+(e.solution||'No verified repair'):'No failures recorded.')
 txt('hint',$('mode').value==='repeat'?'Treat the selected signal as a new occurrence. Existing verified attempts can inform the next investigation.':'Only outcomes logged before this failure qualify. The selected failure and later fixes are excluded from ranking.')
 txt('base','Choose Compare recommendations.');txt('rank','Waiting for recall.');txt('audit','The timeline check uses SQLite as the event source.');txt('msg','')
}
async function load(){
 let d=await call('/events');events=d.events
 for(let [id,arr] of Object.entries({event:events,action:d.actions,signal:d.signals,outcome:d.results})){
 let s=$(id),v=s.value;s.replaceChildren()
 for(let x of arr)s.add(id==='event'?new Option(x.service+' · '+x.environment+' · '+x.event_time,x.id):new Option(x,x))
 if(v&&[...s.options].some(o=>o.value===v))s.value=v
 }
 txt('pending',d.pending+' local outcomes awaiting cloud submission');reset()
}
async function run(fn){
 if(busy)return;busy=true
 document.querySelectorAll('button,select').forEach(x=>x.disabled=true)
 txt('msg','Working…')
 try{await fn()}catch(e){txt('msg',e.message+' · Refresh events to check pending writes.')}
 finally{busy=false;document.querySelectorAll('button,select').forEach(x=>x.disabled=false)}
}
$('event').onchange=()=>{txt('msg','');$('note').value='';$('signal').selectedIndex=0;reset()}
$('signal').onchange=$('mode').onchange=reset
$('refresh').onclick=()=>run(load)
$('compare').onclick=()=>run(async()=>{
 let d=await call('/review',{id:$('event').value,signal:$('signal').value,mode:$('mode').value})
 txt('base',d.baseline.check);line('base','Local rule · '+d.ms[0]+' ms')
 txt('rank',d.ranked.check)
 for(let [label,items] of [['Investigate',d.ranked.options],['Withhold',d.ranked.avoid]])
 for(let a of items)line('rank',label+' · '+a.action+' — '+a.worked+' worked, '+a.failed+' failed, '+a.harm+' harmful.'+(a.n<5?' Limited evidence.':''),label==='Withhold'?'warn':'')
 if(!d.ranked.options.length)line('rank','No supported repair to recommend. Gather more evidence.')
 line('rank',d.linked+' eligible linked records · '+d.ms[1]+' ms including cloud requests')
 txt('audit','Selected outage · '+(d.seconds===null?'No later UP recorded':d.seconds+' seconds')+' · '+d.facts+' recalled excerpts reviewed.')
 for(let p of d.excluded)line('audit','Excluded · '+p,'warn')
 for(let p of d.proof)line('audit','Supporting record · '+p)
 if(d.warning)line('rank',d.warning,'warn')
 txt('pending','Refresh events to check remaining writes.')
 for(let f of d.flags)line('audit',f,'warn')
 if(d.replay)line('audit','Replay filters local outcomes by time. Cloud search uses the current index.');else if(!d.warning&&!d.flags.length)line('audit','No opposite status detected in timestamp-linked or ID-linked excerpts. Unlinked claims remain unverified.')
 for(let a of d.outcomes)line('audit','Selected event feedback · '+a.signal+' / '+a.action+' / '+a.outcome+' · '+a.note)
 txt('msg','Timing measures request processing, not time saved or diagnosis accuracy.')
})
$('form').onsubmit=e=>{e.preventDefault()
 if(confirm('Confirm this is an observed repair outcome for the selected event and signal. Send to Hindsight?'))run(async()=>{
 let r=await call('/record',{id:$('event').value,signal:$('signal').value,action:$('action').value,outcome:$('outcome').value,note:$('note').value})
 $('note').value='';await load();txt('msg',r.message)
 })}
$('retry').onclick=()=>run(async()=>{let r=await call('/retry',{});await load();txt('msg',r.message)})
run(load)
</script></html>"""

if __name__=='__main__':
    import uvicorn
    os.umask(0o077)
    ignore=ROOT/'.gitignore'
    if DB.exists() and (not ignore.exists() or 'backend/data/inframind-lab.sqlite3*' not in ignore.read_text()):
        with ignore.open('a') as out:out.write('\nbackend/data/inframind-lab.sqlite3*\n')
    if not DB.exists() or not (ROOT/'backend/.hindsight-key').exists():sys.exit('Place this file in the InfraMind-AI project root. Phase 5 database and key required.')
    init();timeline()
    print('Open http://127.0.0.1:5180  |  Ctrl+C stops the lab only')
    uvicorn.run(app,host='127.0.0.1',port=5180)
