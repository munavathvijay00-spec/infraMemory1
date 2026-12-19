"""Run inside a fresh demo dashboard container or against a local test server."""
import re, os
from pathlib import Path
import httpx

url='http://127.0.0.1:5190'
password=Path('.session-password').read_text().strip()
with httpx.Client(base_url=url,trust_env=False,timeout=10) as client:
    assert client.get('/').status_code==401
    client.auth=('vijay',password)
    assert 'Demo · Operations overview' in client.get('/').text
    assert any(e['id']=='sample-DOWN' for e in client.get('/events').json())
    page=client.get('/lab/').text
    token=re.search("'X-Lab':'([^']+)'",page)[1]
    for mode in ['repeat','replay']:
        result=client.post('/lab/review',headers={'Origin':url,'X-Lab':token},
            json=dict(id='sample-DOWN',signal='Container stopped',mode=mode))
        result.raise_for_status()
        actions=[x['action'] for x in result.json()['ranked']['options']]
        assert actions==(['Restart service'] if mode=='repeat' else []),actions
    assert 'Local demo summary' in client.post('/brief/-1',json={},headers={'Origin':url,'X-InfraMind':'1'}).json()['text']
print('Demo login, dashboard, sample, recall, replay and local summary passed.')
