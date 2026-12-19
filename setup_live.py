"""Optional local setup for Hindsight Cloud."""
import getpass,os
from pathlib import Path
key=Path(__file__).resolve().parent/'backend/.hindsight-key'
if key.exists():
    raise SystemExit('Key path already exists. Review it before replacing.')
value=getpass.getpass('Paste your Hindsight Cloud key (hidden): ').strip()
if not value or not value.isascii() or any(c.isspace() for c in value):
    raise SystemExit('Invalid input. Nothing written.')
os.umask(0o077)
with key.open('x') as f:
    f.write(value)
print('Saved locally. Run docker compose -f compose.yaml -f compose.live.yaml up --build')
