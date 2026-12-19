from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parent
BASE = 'https://api.hindsight.ai/v1/default/banks/inframind-incidents/memories'

import os
def cloud(payload, recall=False):
    if os.getenv('INFRAMIND_MODE') == 'demo':
        from local_memory import local_memory
        return local_memory(payload, recall)
    key = (ROOT / '.hindsight-key').read_text().strip()
    res = httpx.post(BASE + ('/recall' if recall else ''), json=payload,
                     headers={'Authorization': 'Bearer '+key}, timeout=20, trust_env=False)
    res.raise_for_status()
    data = res.json()
    if not isinstance(data, dict) or not data or data.get('success') is False:
        raise ValueError('Hindsight declined request')
    return data

def retain(doc, tag, content):
    cloud({'items':[dict(document_id=doc, tags=[tag], content=content)]})

def recall(tag):
    data = cloud(dict(tags=[tag], tags_match='any_strict', budget='mid',
                      query='Outages, service recoveries and verified fixes'), True)
    return [f['text'] for f in data.get('results',[]) if isinstance(f,dict) and f.get('text')]
