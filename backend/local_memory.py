"""Deterministic tag matching for the keyless demo. No external requests."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

def local_memory(payload, recall=False):
    path = Path(__file__).parent / 'data' / 'demo-memory.sqlite3'
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY, content TEXT, tags TEXT)')
        if recall:
            tags = set(payload['tags'])
            results = []
            for doc, text, stored in db.execute('SELECT * FROM documents ORDER BY rowid DESC'):
                if tags.issubset(json.loads(stored)):
                    results.append(dict(document_id=doc, text=text))
                if len(results) >= 100:
                    break
            return {'results': results}
        for item in payload['items']:
            db.execute('INSERT OR REPLACE INTO documents VALUES(?,?,?)',
                       (item['document_id'], item['content'], json.dumps(item['tags'])))
        return {'success': True}
