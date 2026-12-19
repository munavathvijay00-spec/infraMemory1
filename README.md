# InfraMind AI

Munavath Vijay · Incident monitoring and repair memory

Uptime Kuma sends service transitions to a FastAPI webhook. The Memory Lab uses Hindsight Cloud to retrieve past repairs and checks them against local SQLite records before suggesting an investigation. Operators decide what to do. No repair runs automatically.

## Project layout

- `backend/` contains the webhook, incident analysis, dashboard server and Docker build.
- `frontend/` contains the operations console.
- `InfraMindLab.py` contains the memory API, evidence checks and embedded Lab interface.
- `InfraMindStart.py` launches the local unified dashboard.
- `tests/verify_memory.py` checks decisions against simulated incidents.

## Run locally on macOS

Use Python 3.12 and Docker Desktop. From the repository root run

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python tests/verify_memory.py
mkdir -p backend/data
(umask 077 && touch backend/.hindsight-key)
chmod 600 backend/.hindsight-key
nano backend/.hindsight-key
```

Put only your Hindsight Cloud API key in that file. Configure access to the bank `inframind-incidents`. Keep the key out of Git. Start Docker Desktop, then run

```sh
docker compose up -d --build uptime-kuma backend
.venv/bin/python InfraMindStart.py
```

Choose a temporary dashboard password with at least 12 ASCII characters. Sign in as `vijay` at http://127.0.0.1:5190 and open /lab/. Keep the launcher running.

Create an administrator account at http://127.0.0.1:3001. Configure a Webhook notification using POST, preset application/json and http://backend:8100/webhook. Enable it on a monitor you control. Use a disposable demo service for outage tests. Confirm both DOWN and UP before recording a successful repair.

## Evidence and limits

Use Compare recommendations for a hypothetical recurrence or replay a historical event. The baseline gives a local diagnostic check. A suggestion also requires matching retrieved evidence. Matching failures block an action. Positive evidence expires after 90 days. Replay filters local outcomes by time but queries the current cloud index. The Lab reads the latest 2,000 transitions. Review warnings against the source logs.

The optional `--live` check targets demo monitor 4. It can submit supported pending dashboard imports and consume cloud credits. The offline suite measures policy behavior only. No production accuracy or time savings have been established.

Keep this development setup on localhost. The dashboard login does not protect direct backend access on port 8100. Avoid private information in service names and repair notes sent to Hindsight.

## Dependencies

[Uptime Kuma](https://github.com/louislam/uptime-kuma) runs as an upstream Docker image. [Hindsight](https://github.com/vectorize-io/hindsight) provides memory storage and retrieval. These projects retain their own licenses.

## Repository edition

This edition combines the V6 Memory Lab and launcher with an adapted incident desk and reconstructed FastAPI and Compose services. It is a clean setup. It does not contain the original Mac database, credentials or monitor configuration.

The upstream Vue frontend and Node.js backend are available in the pinned vendor/uptime-kuma submodule. Use `git submodule update --init vendor/uptime-kuma` to inspect them. Compose uses the official rolling v2 image, which can differ from the pinned source snapshot.

Run `python tests/integration.py` with the environment active for a temporary database and mocked cloud test. For a local demo run `docker compose up -d demo`, monitor http://demo:80 in Kuma under the name InfraMind Demo Service and enable the webhook. After a healthy check, use `docker compose stop demo`, wait for DOWN, then `docker compose start demo` and wait for UP. Select the recovered outage in the Lab. Save the observed action and compare it against a hypothetical recurrence. Use the monitor ID actually assigned by Kuma for analysis.

Dashboard imports recognize exact Lab labels in the cause and solution fields, plus the original controlled demo description. For other text record a structured outcome in the Lab. Pending event uploads can be retried via POST /retry on the local backend. The Lab has a separate retry button for repair submissions.
