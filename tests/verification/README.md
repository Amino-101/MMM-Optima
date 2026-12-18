# Verification scripts

Standalone scripts written to live-verify specific bug fixes against a
running instance of the app, rather than relying on static code review
alone. Not a pytest suite (see the production-readiness backlog in
`CLAUDE.md` for that gap) — these are one-off, manually-run checks kept
around so the same scenario can be re-run later if the relevant code
changes again. Feel free to restructure/convert to pytest when the real
test suite gets built.

## Prerequisites

Most of these hit a live backend, so start it first:

```bash
uvicorn app.main:app --reload --port 8000
```

MongoDB must be running (native service or Docker, port 27017). Each
script registers its own throwaway user and deletes its own test project
when done — safe to re-run, no manual cleanup needed.

## Scripts

- **`verify_dataset_collinearity_validation.py`** — proves the dataset
  validation fix: derives a channel from a source channel (near-identical
  spend series), confirms `multicollinearity` correctly flags it as a
  positive control while the source is still active, then excludes the
  source and confirms the warning goes away. Hits the live API.

- **`verify_dataset_append_and_enrich.py`** — end-to-end check that
  Append KPI, Append Controls, and Add Transform (enrich) are correctly
  wired to the backend: uploads real KPI/controls CSVs and runs a
  transform, then asserts the resulting stats/channels actually changed
  as expected. Hits the live API.

- **`verify_bayesian_mmm_priors.py`** — direct unit-style test of
  `BayesianMMM` (the MAP+Laplace fallback runner), imported and called
  directly with synthetic data (no server needed). Confirms
  `roi_prior_mean`/`roi_prior_std` genuinely pull the fitted coefficients
  toward the prior instead of being silently ignored.

- **`verify_mmm_run_config_fixes.py`** — full live create-run → poll →
  results round trip against the real installed Google Meridian backend.
  Sets one channel to `include: false` and non-default
  `target_accept_prob`/`baseline_prior_std`/`trend_prior_std`, trains a
  "quick" profile run (~2-4 min), and confirms the excluded channel is
  genuinely absent from the trained results with no errors from the new
  config wiring. Hits the live API — slowest of the four.

- **`verify_drive_listing.py`** — diagnoses an empty Google Drive
  listing: prints granted-vs-requested scopes and compares the app's own
  query against a shared-drives one and an unfiltered one, so you can see
  which assumption is wrong. Needs a stored Drive connection.

- **`verify_bigquery_listing.py`** — the BigQuery counterpart, six
  ordered steps that stop at the first break and name the fix: stored
  token decrypt → granted-vs-requested scopes → `projects.list` →
  `list_resources()` → `fetch_resource_csv()` → the read-only guard.
  Steps 4-5 call the connector itself, so it verifies the app's wiring
  rather than a parallel reimplementation. Needs a stored BigQuery
  connection; no server required.

- **`verify_provider_browse_live.py`** — the provider-agnostic browse
  surface over real HTTP. Part A (no Google consent needed) checks the
  catalog capability fields the import UI renders from, the generated
  consent URL's scope/redirect/`access_type`, and every refusal path
  (unconnected → 400 naming the provider, unknown → 404, unauthenticated
  → 403, oauth_state token rejected as a bearer). Part B is the refactor
  regression: it re-lists whatever provider is really connected through
  the generic `{provider}/resources` route and asserts the deprecated
  Drive-specific route still agrees with it. Hits the live API.

## Running one

```bash
python tests/verification/verify_dataset_collinearity_validation.py
```

(`verify_bayesian_mmm_priors.py` doesn't need the server running — it
imports the runner directly.)
