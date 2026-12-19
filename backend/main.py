"""Local webhook receiver. Only selected monitor fields are retained."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from threading import Lock
import httpx
from fastapi import FastAPI, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field
from intelligence import ROOT, retain, recall

app = FastAPI(title='InfraMind AI')
dbfile = ROOT / 'data/incidents.db'
dbfile.parent.mkdir(exist_ok=True)
worker = Lock()

@contextmanager
def database():
    c = sqlite3.connect(dbfile, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()

with database() as db:
    db.executescript("""
    CREATE TABLE IF NOT EXISTS incidents(id TEXT PRIMARY KEY,monitor_id TEXT,
    service TEXT,state TEXT,event_time TEXT,environment TEXT,synced INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS resolutions(incident_id TEXT PRIMARY KEY,cause TEXT,solution TEXT,created TEXT);
    CREATE INDEX IF NOT EXISTS monitor_time ON incidents(monitor_id,event_time);
    """)

def rows(sql,args=()):
    with database() as c:
        return [dict(x) for x in c.execute(sql,args)]

def scope(e):
    return f"inframind-{e['environment']}-{e['monitor_id']}"

@app.get('/health')
def health():
    return dict(backend='running',database='initialized',memory_bank='inframind-incidents',
                key_configured=(ROOT/'.hindsight-key').is_file())

@app.get('/statistics')
def statistics():
    return rows("""SELECT count(*) total_events,count(distinct monitor_id) services,
    count(case when state='DOWN' then 1 end) down_events,
    count(case when state='UP' then 1 end) up_events,
    count(case when synced=0 then 1 end) pending_sync,
    (select count(*) from resolutions) verified_resolutions FROM incidents""")[0]

@app.get('/incidents')
def incidents():
    return {'incidents':rows('SELECT * FROM incidents ORDER BY event_time DESC LIMIT 100')}

@app.post('/retry')
def flush():
    with worker:
        for e in rows('SELECT * FROM incidents WHERE synced=0 ORDER BY event_time LIMIT 10'):
            try:
                retain('event-'+e['id'], scope(e),f"{e['service']} reported {e['state']} at {e['event_time']} UTC.")
            except (httpx.HTTPError,OSError,ValueError):
                break
            with database() as c:
                c.execute('UPDATE incidents SET synced=1 WHERE id=?',(e['id'],))
    return statistics()

@app.post('/webhook')
def webhook(payload:dict, tasks:BackgroundTasks):
    hb, m = payload.get('heartbeat'), payload.get('monitor')
    if not hb and not m:
        return {'status':'Test received'}
    try:
        mid = str(int(m['id']))
        if hb.get('monitorID') is not None and str(hb['monitorID'])!=mid:
            raise ValueError
        name = str(m['name']).strip()[:120]
        date = datetime.fromisoformat(hb['time'].replace('Z','+00:00'))
        if date.tzinfo:
            date = date.astimezone(timezone.utc).replace(tzinfo=None)
        stamp = date.isoformat(' ',timespec='milliseconds')
        if hb['status'] not in (0,1):
            return {'status':'Ignored transitional heartbeat'}
        state = ['DOWN','UP'][hb['status']]
    except (AttributeError,ValueError,TypeError,KeyError):
        raise HTTPException(422,'Invalid monitor or heartbeat')
    env = 'demo' if 'demo' in name.lower() else 'default'
    ident = sha256(f'{env}|{mid}|{stamp}|{state}'.encode()).hexdigest()[:24]
    with database() as c:
        c.execute('INSERT OR IGNORE INTO incidents VALUES(?,?,?,?,?,?,0)',(ident,mid,name,state,stamp,env))
    tasks.add_task(flush)
    return {'id':ident}

class Fix(BaseModel):
    incident_id:str
    cause:str=Field(min_length=5,max_length=500)
    solution:str=Field(min_length=5,max_length=1000)
    verified:bool

@app.post('/resolution')
def resolution(f:Fix):
    events=rows('SELECT * FROM incidents WHERE id=? AND state="DOWN"',(f.incident_id,))
    if not f.verified or not events:
        raise HTTPException(400,'Select a verified outage')
    e=events[0]
    later=rows('SELECT * FROM incidents WHERE monitor_id=? AND environment=? AND event_time>? ORDER BY event_time LIMIT 1',
               (e['monitor_id'],e['environment'],e['event_time']))
    if not later or later[0]['state']!='UP' or later[0]['service']!=e['service']:
        raise HTTPException(409,'No matching recovery')
    try:
        retain('resolution-'+f.incident_id, scope(e),f'Operator verified cause {f.cause}. Repair {f.solution}')
    except (httpx.HTTPError,OSError,ValueError):
        raise HTTPException(502,'Cloud unavailable. Retry saving.')
    with database() as c:
        c.execute('INSERT OR REPLACE INTO resolutions VALUES(?,?,?,?)',
                  (f.incident_id,f.cause,f.solution,datetime.now(timezone.utc).isoformat()))
    return {'status':'Verified resolution stored'}

@app.get('/analysis/{mid}')
def analysis(mid:int):
    events=rows('SELECT * FROM incidents WHERE monitor_id=? ORDER BY event_time DESC',(str(mid),))
    if not events:
        raise HTTPException(404,'Monitor missing')
    e=events[0]
    states = [x['state'] for x in reversed(events)
              if scope(x)==scope(e) and x['service']==e['service']]
    count = sum(state == 'DOWN' and (i == 0 or states[i-1] != 'DOWN')
                for i, state in enumerate(states))
    fixes=rows("""SELECT r.* FROM resolutions r JOIN incidents i ON i.id=r.incident_id
    WHERE i.monitor_id=? AND i.environment=? AND i.service=? ORDER BY created DESC""",(str(mid),e['environment'],e['service']))
    checks = []
    if e['state']=='DOWN':
        checks = ['Check whether the service process is running.',
                  'Check application and container logs.',
                  'Verify configured URL and network connectivity.',
                  'Review recent deployment changes.']
    if count >= 3:
        checks.append('Investigate recurring outages and compare timelines.')
    try:
        facts=recall(scope(e))
    except (httpx.HTTPError,OSError,ValueError):
        facts=[]
        checks.append('Cloud recall unavailable. Showing local evidence.')
    return dict(service=e['service'],environment=e['environment'],current_recorded_status=e['state'],
                outage_count=count,recurring_failure=count>=3,root_cause_status='Requires verification',previous_verified_resolutions=fixes,
                recommended_checks=checks,historical_memories=facts)

# Only seed a fresh demo volume. Live storage remains independent.
import os
if os.getenv('INFRAMIND_MODE') == 'demo' and not statistics()['total_events']:
    from datetime import timedelta
    now = datetime.now(timezone.utc)
    with database() as c:
        for n, state in enumerate(('DOWN','UP')):
            t = (now - timedelta(minutes=3-n)).strftime('%Y-%m-%d %H:%M:%S.000')
            c.execute('INSERT OR IGNORE INTO incidents VALUES(?,?,?,?,?,?,0)',
                      ('sample-'+state,'-1','Sample Nginx · simulated',state,t,'demo'))
        c.execute('INSERT OR IGNORE INTO resolutions VALUES(?,?,?,?)',
                  ('sample-DOWN','Container stopped','Restart service',now.isoformat()))
    flush()
