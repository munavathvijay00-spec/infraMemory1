"""Run from project root. All writes are in a temporary directory."""
import sys, tempfile, os, shutil
os.environ.pop("INFRAMIND_MODE",None)
from pathlib import Path
from fastapi.testclient import TestClient
root=Path.cwd()
with tempfile.TemporaryDirectory() as tmp:
    for name in ['backend','frontend']:
        shutil.copytree(root/name,Path(tmp,name),ignore=shutil.ignore_patterns('data','.hindsight-key','__pycache__'))
    for name in ['InfraMindStart.py','InfraMindLab.py']:
        shutil.copy(root/name,tmp)
    sys.path[:0]=[tmp,str(Path(tmp,'backend'))]
    try:
        import main
        main.retain=lambda *args: None
        main.recall=lambda tag: []
        api=TestClient(main.app)
        def send(status):
            payload={'monitor':{'id':4,'name':'Test demo'},'heartbeat':{'status':status,'time':f'2026-01-01 10:0{status}:00'}}
            return api.post('/webhook',json=payload).json()['id']
        key=send(0)
        assert send(0)==key
        fix=dict(incident_id=key,verified=True,cause='Container stopped',solution='Restart service')
        assert api.post('/resolution',json=fix).status_code==409
        send(1)
        assert api.post('/resolution',json=fix).status_code==200
        assert api.get('/statistics').json()['total_events']==2
        assert api.get('/analysis/4').json()['current_recorded_status']=='UP'
        import InfraMindStart as server
        web=TestClient(server.app,base_url='http://localhost')
        assert web.get('/').status_code==401
        web.headers['authorization']=server.auth
        for path in ['/','/lab/','/lab/events','/metrics/4']:
            assert web.get(path).status_code==200,path
        assert '60.000' in web.get('/metrics/4').text
        print('Integration checks passed')
    finally:
        os.chdir(root)
