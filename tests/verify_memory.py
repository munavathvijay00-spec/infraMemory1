"""Run from the project root with .venv/bin/python tests/verify_memory.py [--live]."""
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path.cwd()))
import InfraMindLab as lab

signal='Container stopped'
action='Restart service'
def event(i,day):
    return dict(id=i,event_time=f'2026-01-{day:02} 00:00:00',service='Fixture',
                monitor_id='4',environment='demo',state='DOWN')
rows=[event('past',1),dict(event('up',2),state='UP'),event('target',3),event('future',5)]
attempt=dict(event='past',note='Test',created='2026-01-02 00:00:00',signal=signal,
             action=action,outcome='Worked',synced=1,doc='example')
cases=[
 ('Prior success',{},True,True),
 ('Different signal',dict(signal='DNS error'),True,False),
 ('Failed fix',dict(outcome='Failed'),True,False),
 ('Harmful fix',dict(outcome='Made worse'),True,False),
 ('Pending sync',dict(synced=0),True,False),
 ('Cloud missed document',{},False,False),
 ('Same incident',dict(event='target'),True,False),
 ('Future incident',dict(event='future'),True,False),
 ('Late annotation',dict(created='2026-01-04 00:00:00'),True,False)]
print('Offline replay • synthetic evidence • simulated cloud')
failed=[]
for name,changes,hit,expected in cases:
    docs=[dict(document_id='example',text='Fixture')] if hit else []
    with patch.object(lab,'timeline',return_value=rows), patch.object(lab,'read',return_value=[{**attempt,**changes}]), patch.object(lab,'cloud',return_value={'results':docs}):
        r=lab.review(dict(id='target',signal=signal,mode='replay'))
    opts=[o['action'] for o in r['ranked']['options']]
    ok=opts==([action] if expected else []) and not r['baseline']['options']
    if not ok:failed.append(name)
    print('PASS' if ok else 'FAIL',name,'→',opts or 'Withheld')
print(len(cases)-len(failed),'/',len(cases),'policy checks passed')
if failed:sys.exit(1)
def check(name,events,attempts,facts,expected):
    with patch.object(lab,'timeline',return_value=events), patch.object(lab,'read',return_value=attempts), patch.object(lab,'cloud',return_value={'results':facts}):
        result=lab.review(dict(id='target',signal=signal,mode='replay'))
    if bool(result['ranked']['options'])!=expected:raise SystemExit('FAIL '+name)
    print('PASS',name)
a=[attempt]
d=[dict(document_id='example',text='Restarted service')]
check('No recovery',rows[::2],a,d,False)
check('Conflicting excerpt',rows,a,d+[dict(document_id='example',text='UP at 2026-01-01 00:00:00')],False)
check('Broken cloud response',rows,a,None,False)
check('Duplicate evidence',rows,a+a,d,False)
check('Changed service', [dict(x,service='Other') if x['id']=='target' else x for x in rows],a,d,False)
check('Stale success',[dict(x,event_time='2026-06-01 00:00:00') if x['id']=='target' else x for x in rows],a,d,False)
check('Simultaneous state conflict',rows+[dict(event('extra',1),state='UP')],a,d,False)
check('Recovery after cutoff',[rows[0],dict(rows[1],event_time='2026-01-04 00:00:00'),rows[2]],a,d,False)
more=rows+[dict(event('older',1),event_time='2025-12-30 00:00:00'),dict(event('up2',1),state='UP',event_time='2025-12-31 00:00:00')]
negative=dict(attempt,event='older',doc='bad',outcome='Failed')
check('Missing failed document',more,a+[negative],d,False)
check('Two independent recoveries',more,a+[dict(negative,outcome='Worked')],d+[dict(document_id='bad',text='Restarted')],True)
if '--live' in sys.argv:
    events=[e for e in lab.timeline() if str(e['monitor_id'])=='4' and e['environment']=='demo' and e['state']=='DOWN']
    if not events:sys.exit('No demo outage for monitor 4.')
    e=next((x for x in events if x.get('solution')),events[0])
    print('Live demo event',e['event_time'],'Dashboard resolution present:',bool(e.get('solution')))
    attempts=lab.read('SELECT signal,action,outcome,synced FROM attempts WHERE event=?',(e['id'],))
    print('Lab attempts:',attempts or 'None recorded for this event')
    try:
        for mode in ('repeat','replay'):
            r=lab.review(dict(id=e['id'],signal=signal,mode=mode))
            print('Warnings',r['warning'],'Excluded',r['excluded']);print(mode,'| baseline:',r['baseline']['check'],'| options:',r['ranked']['options'],'| withheld:',r['ranked']['avoid'],'| timeline warnings:',len(r['flags']))
    except lab.HTTPException as exc:sys.exit(str(exc.detail))
