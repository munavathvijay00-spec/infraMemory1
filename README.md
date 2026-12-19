# InfraMind AI

Munavath Vijay · Incident monitoring and repair memory

Uptime Kuma sends service transitions to a FastAPI webhook. The Memory Lab uses Hindsight Cloud to retrieve past repairs and checks them against local SQLite records before suggesting an investigation. Operators decide what to do. No repair runs automatically.

## Project layout

- `backend/` contains the webhook, incident analysis, dashboard server and Docker build.
- `frontend/` contains the operations console.
- `InfraMindLab.py` contains the memory API, evidence checks and embedded Lab interface.
- `InfraMindStart.py` launches the local unified dashboard.
- `tests/verify_memory.py` checks decisions against simulated incidents.

## Quick start

Install Git and Docker Desktop with Compose v2 on macOS or Windows, or Docker Engine with Compose v2 on Linux. Use Linux containers. Internet access is needed for the first build. Free ports 5190 and 3001 first. Run these commands in a new directory.

```sh
git clone https://github.com/munavathvijay00-spec/infraMemory1.git
cd infraMemory1
docker compose up --build
```

Open http://127.0.0.1:5190 and use **vijay** with the temporary demo password printed by the dashboard container. Leave this terminal running. If the line scrolls away, run `docker compose exec dashboard cat .session-password` in another terminal from the project folder. The password changes on restart. Keep the logs private.

The demo uses local SQLite and tag matching. No key, Python installation or monitor setup is needed to explore the simulated outage. Hindsight Cloud and AI inference are disabled in this mode.

1. Open **Memory Lab** and choose the simulated Nginx outage.
2. Choose **Container stopped** and **Hypothetical next outage**, then compare. A fresh demo should show **Restart service** with limited evidence.
3. Choose **Replay this outage**. The later repair is excluded.

Check services with `docker compose ps`. Run `docker compose exec dashboard python tests/smoke.py` against the fresh demo to check authenticated routes and comparison behavior. This test performs a comparison and can import the sample outcome. Stop with Ctrl+C or `docker compose down`. Named volumes preserve data.

## Optional live Hindsight Cloud

Use a separate project name for live mode to isolate monitoring settings. Stop the demo first. Configure a Hindsight Cloud key with access to the bank `inframind-incidents`. With Python 3 run `python3 setup_live.py` (Windows `py setup_live.py`) or create a private plain-text file at `backend/.hindsight-key` containing only the key. Never commit it. Run

```sh
docker compose -p inframind-live -f compose.yaml -f compose.live.yaml up --build
```

Read the temporary login password in a second terminal with `docker compose -p inframind-live -f compose.yaml -f compose.live.yaml exec dashboard cat .session-password`. Use the same Compose prefix for live stop, start and down commands. Live mode has separate empty volumes. No sample is imported. Cloud actions may use credits.

Create an admin at http://127.0.0.1:3001. Set a Webhook notification to POST preset application/json to http://backend:8100/webhook and enable it for a monitor you control. Only monitor names and notes suitable for cloud processing should be used. The backend is internal to Compose.

## Developer checks

In a Python 3.12 virtual environment run `python -m pip install -r requirements.txt`, then `python tests/verify_memory.py` and `python tests/integration.py`. These tests use synthetic data. The dashboard launcher runs inside Compose via Uvicorn. Use Compose for startup.

## Evidence and limits

Use Compare recommendations for a hypothetical recurrence or replay a historical event. The baseline gives a local diagnostic check. A suggestion also requires matching retrieved evidence. Matching failures block an action. Positive evidence expires after 90 days. Replay filters local outcomes by time but queries the current cloud index. The Lab reads the latest 2,000 transitions. Review warnings against the source logs.

The offline suite measures policy behavior only. No production accuracy or time savings have been established.

Keep this development setup on localhost. Never expose the internal backend on port 8100. Avoid private information in service names and repair notes sent to Hindsight.

## Dependencies

[Uptime Kuma](https://github.com/louislam/uptime-kuma) runs as an upstream Docker image. [Hindsight](https://github.com/vectorize-io/hindsight) provides memory storage and retrieval. These projects retain their own licenses.

## Repository edition

This edition combines the V6 Memory Lab and launcher with the original Operations Console and FastAPI dashboard adapted for Docker, plus a compatible webhook and storage backend. It is a clean setup. It does not contain the original Mac database, credentials or monitor configuration.

The upstream Vue frontend and Node.js backend are available in the pinned vendor/uptime-kuma submodule. Use `git submodule update --init vendor/uptime-kuma` to inspect them. Compose uses the official rolling v2 image, which can differ from the pinned source snapshot.

Run `python tests/integration.py` with the environment active for a temporary database and mocked cloud test. For a monitored exercise in live mode, monitor http://demo:80 in Kuma under the name InfraMind Demo Service and enable the webhook. After a healthy check, use `docker compose -p inframind-live -f compose.yaml -f compose.live.yaml stop demo`, wait for DOWN, then `docker compose -p inframind-live -f compose.yaml -f compose.live.yaml start demo` and wait for UP. Select the recovered outage in the Lab. Save the observed action and compare it against a hypothetical recurrence. Use the monitor ID actually assigned by Kuma for analysis.

Dashboard imports recognize exact Lab labels in the cause and solution fields, plus the original controlled demo description. For other text record a structured outcome in the Lab. Pending event uploads can be retried via POST /retry on the local backend. The Lab has a separate retry button for repair submissions.
