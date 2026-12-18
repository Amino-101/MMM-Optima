# MMM-Optima

**Bayesian marketing mix modeling, from raw spend data to a budget recommendation.**

MMM-Optima measures how much each marketing channel actually drives sales, then tells you how to move budget to get more out of the same spend. It runs real Bayesian inference with [Google Meridian](https://github.com/google/meridian) and wraps it in a full web app: data import, model training, insights, scenarios and an optimizer.

![Python](https://img.shields.io/badge/Python_3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB-47A248?logo=mongodb&logoColor=white)
![React](https://img.shields.io/badge/React_19-20232A?logo=react&logoColor=61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-06B6D4?logo=tailwindcss&logoColor=white)
![pytest](https://img.shields.io/badge/tested_with-pytest-0A9EDC?logo=pytest&logoColor=white)

> Marketing site: [mmm-optima-website](https://github.com/Amino-101/mmm-optima-website)

## What it does

```
Create project → Import data → Train model → Read insights → Plan scenarios → Optimize budget
```

- **Import data** from CSV upload, Google Drive, Google BigQuery (table picker or your own read only SQL) or Amazon S3. Columns are inspected server side and mapped with pickers, never guessed.
- **Train models** with Google Meridian's Hamiltonian Monte Carlo, with a lightweight numpy/scipy MAP + Laplace fallback behind the same interface. Per channel priors for ROI, adstock and saturation.
- **Read insights**: ROI per channel, contributions, response curves, baseline decomposition, fit metrics and MCMC diagnostics. Download the trained model file.
- **Plan scenarios** without refitting: trend and seasonal baseline, per period spend schedules (ramps), geometric carry over, cost inflation, long horizon warnings. Export to CSV.
- **Optimize budget** with multi start SLSQP on fitted Hill curves, in both directions (maximize KPI or minimize spend), with per channel constraints and equimarginal diagnostics.
- **Derived channels**: 11 transforms (lag, moving average, share, adstock, Hill and more) with a live before and after preview, added to models as control variables.

## Engineering highlights

- **Clean layering** on every domain: routes → controllers → services → models. Nothing under `services/` imports FastAPI.
- **Pluggable data connectors**: OAuth and credential connectors are separate interfaces, and "browsable" is a mixin. Adding Amazon S3 took one new file and two registry lines, with no route, schema or frontend change.
- **Hand rolled AWS SigV4** (about 60 lines, no boto3), verified against AWS's published test vectors.
- **Security**: integration tokens encrypted at rest with Fernet, purpose scoped JWTs so an OAuth `state` can't be replayed as a login, a read only SQL guard in front of BigQuery.
- **Correctness first**: a review pass found and fixed an adstock double count that inflated ROI 2 to 2.5x, each fix shipped with a regression test.
- **Design system**: one token file drives every color, a colorblind checked data palette, WCAG contrast on controls, reduced motion support.
- **390+ tests** (pytest unit + integration against an isolated MongoDB database) plus a [Bruno](https://www.usebruno.com/) API collection.

## Tech stack

| Layer | Tools |
|---|---|
| Modeling | Google Meridian (TensorFlow Probability HMC), numpy, scipy |
| Backend | FastAPI, Pydantic v2, Motor / MongoDB, httpx |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS, Recharts |
| Integrations | Google Drive, Google BigQuery, Amazon S3 |
| Testing | pytest, Bruno |
| Ops | Docker, docker compose |

## Getting started

### Prerequisites

- **Python 3.11 to 3.13** (3.12 recommended). Not 3.14 yet: TensorFlow and `orjson` have no prebuilt Windows wheels for it.
- Node.js 20+
- MongoDB on port `27017` (native service or `docker run -d -p 27017:27017 mongo:7.0`)

### 1. Clone and configure

```bash
git clone https://github.com/Amino-101/MMM-Optima.git
cd MMM-Optima
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"   # paste into SECRET_KEY
```

### 2. Backend

```bash
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt    # heavy: Meridian pulls in TensorFlow, expect 1 to 2 GB
uvicorn app.main:app --reload --port 8000
```

API docs at http://localhost:8000/docs. If `google-meridian` can't be imported, the app falls back to the lighter `BayesianMMM` engine automatically.

### 3. Frontend

```bash
cd frontend
npm install
npm run dev                        # http://localhost:5173
```

### Or with Docker

```bash
docker-compose up --build          # MongoDB + backend
cd frontend && npm run dev         # frontend
```

Sample datasets are in `sample-data/`, or generate a synthetic one from the Datasets page.

### Integrations (optional)

Google Drive and BigQuery need a Google OAuth client in `.env` (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and the redirect URIs). S3 is connected from the Settings page with an access key pair. Without them the app runs normally and the buttons stay disabled.

## Tests

```bash
pip install -r requirements-test.txt
python -m pytest tests/unit tests/integration
```

Integration tests need MongoDB running. They use an isolated `mmm_optima_test` database and drop it at the end.

## Project structure

```
MMM-Optima/
├── app/                  FastAPI backend
│   ├── routes/           API endpoints, one folder per domain
│   ├── controllers/      HTTP orchestration
│   ├── services/         modeling, forecasting, data management, integrations
│   ├── models/           MongoDB documents
│   ├── schemas/          Pydantic contracts
│   └── core/             config, database, security
├── frontend/src/
│   ├── pages/            one folder per module (page, modals, components, types)
│   ├── components/ui/    shared UI kit (Table, Modal, Select, ...)
│   └── components/charts/
├── tests/                unit, integration and live verification scripts
├── bruno/                API test collection
├── sample-data/          example MMM datasets
└── MMM-MATURITY-ROADMAP.md
```

## Roadmap

Out of sample validation, CI, geo hierarchical models, experiment calibration and full posterior intervals. See [MMM-MATURITY-ROADMAP.md](MMM-MATURITY-ROADMAP.md).
