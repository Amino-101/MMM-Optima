# MMM-Optima — Project Context

This file is auto-loaded at the start of every Claude Code session in this
repo. It exists so a new session can pick up work without re-scanning the
whole codebase. Keep it updated as work progresses — update the "Current
status" and "Next up" sections whenever a work session ends; keep the
"Architecture" section accurate as the code evolves.

## What this is

SaaS platform for Marketing Mix Modeling (MMM): analyzes marketing channel
impact on sales/revenue and recommends budget allocation. Full stack:
FastAPI + MongoDB backend, React 19 + Vite frontend, Google Meridian (real
Bayesian HMC) with a numpy/scipy MAP+Laplace fallback (`BayesianMMM`) when
the `meridian` package isn't installed — **it IS installed in this repo's
`.venv`**, so the real Meridian HMC path is what actually runs by default,
not the fallback.

Golden path: create project → import/generate dataset → train a model run
→ view insights (ROI, contributions, response curves, diagnostics) →
forecast scenarios / optimize budget.

## Architecture

**Backend** (`app/`) — routes → controllers → services → models,
consistently applied across every domain (auth, projects, data_management,
mmm_model, forecasting). `MeridianService` abstracts real Google Meridian
HMC (`meridian_runner.py`) vs. `BayesianMMM` (MAP+Laplace,
`bayesian_runner.py`) behind an identical interface. `ScenarioEngine`
(forecasting) does Hill-curve fitting from stored model results — no re-fit
needed for scenarios/optimize.

**Key backend endpoints (all under `/api/v1`):**
- Auth: login, register, /me
- Projects: full CRUD
- Datasets: CRUD, CSV import, dummy generation, validation, stats,
  visualize, channel management, enrich (derived channels), append KPI/controls, export (CSV/JSON)
- MMM Model runs: create, fit (BackgroundTasks), results (ROI, fit metrics,
  diagnostics, baseline, response curves), contributions, predict,
  **`GET /runs/{run_id}/download`** (trained model file — `.binpb` Meridian
  proto or `.joblib` BayesianMMM — saved during training to `model_store/`)
- Forecasting: create/list/get/delete scenarios, **`GET /scenarios/{id}/export`**
  (CSV StreamingResponse with real dates from model decomposition), compare,
  optimize (SLSQP Hill-curve), legacy forecast/optimize routes (deprecated)

**Frontend** (`frontend/src/pages/`) — every page lives in its own folder:
```
pages/{Module}/
  {Module}Page.tsx     — orchestration only
  types.ts             — shared interfaces
  constants.ts         — shared constants
  utils.ts             — shared formatters
  modals/              — one file per modal, self-contained
  components/          — one file per non-modal sub-component
```
9 modules: Dataset, Runs, Forecasting (the 3 big ones), Projects,
Login, Register, ProjectOverview, Insights, Settings.

**Shared reusable UI** (`components/ui/`):
- `Checkbox.tsx` — clickable + `CheckboxIndicator` visual-only variant
- `ContextMenu.tsx` — generic right-click menu (takes an `items` array)
- `Table.tsx` — sortable (click header → asc/desc/none), optional built-in
  pagination (`pageSize` prop, sorts full set then slices), optional
  right-click Export CSV / Export Excel menu. **Any new table must use this.**
- `Button`, `Card`, `Input`, `Select`, `Modal`, `Badge`, `Spinner`,
  `EmptyState`, `ErrorBanner`, `ConfirmDialog`

**Shared chart utilities** (`components/charts/`):
- `ChartCard.tsx`, `ChartPanel.tsx` — Recharts wrappers
- `chartExport.ts` — `exportNodeAsPng`, `exportRowsAsCsv`, `exportRowsAsXlsx`,
  `exportScenarioAsXlsx` (client-side XLSX, kept for backward compat but
  superseded by the backend CSV API for scenarios)

**Auth** (`contexts/AuthContext.tsx`):
- `skipMeRef` prevents duplicate `/me` call when `login()` already fetched it
- 15s axios timeout on all requests (prevents infinite `isLoading`)
- 401 interceptor skips redirect if already on `/login` or `/register`

**Model persistence** (`model_store/`):
- After every successful training run, `MeridianService.save_model()` is
  called in `_fit_model_background`. Meridian → `.binpb` proto; BayesianMMM
  → `.joblib`. Path stored as `model_file_path` on the MongoDB run document.
  Save failure is non-fatal (logged, run still marked TRAINED).
- `model_store/` exists at project root; files named `{run_id}.{ext}`.
- Runs trained before this feature have no `model_file_path` → 404 with
  a "retrain to generate" message on the download endpoint.

## Current status (as of end of this session — 2026-08-23)

All work from multiple sessions is in the working tree (not committed).
Work done across all sessions, in order:

1. **Bruno API test collection** — negative-path tests (Auth, Health, MMM
   Models missing dataset, Projects missing name). 75 .bru files total.
2. **Backend bug fixes** — route shadowing (optimize), dead code removal,
   deprecated legacy routes, dataset validation now filters active channels.
3. **Dataset page channel-list UX** — search + pagination, multi-select
   checkboxes, right-click context menu, themed Checkbox component.
4. **Full frontend restructuring** — 9-module page convention.
5. **MMM "Create Model Run" modal audit** — 4 dead-config bugs fixed and
   live-verified (channel include:false no-op, target_accept_prob not wired,
   BayesianMMM regularization dead, baseline_prior_std mapping for Meridian).
   `trend_prior_std` intentionally not mapped to Meridian (deliberate).
6. **Forecasting UI/UX polish** — ScenarioDetailModal (search, pagination,
   widen, table bug fixes), CreateScenarioModal (model selector, per-run ROI),
   reusable Table.tsx component, ROI/ROAS terminology unified platform-wide
   (backend field renamed from `roas` → `roi`), CompareResult.tsx overhaul
   (4 charts, gold winner highlight).
7. **Budget Optimizer polish** — ScenarioEngine 4 bugs fixed (upper bound,
   infeasibility pre-check, multi-start SLSQP for non-concave, equimarginal
   KKT diagnostics), Optimizer UI (reference scenario selector, constraint
   pagination/search, save-as-scenario bar), OptimizationResult full chart
   overhaul (horizontal bars, log toggle, equimarginal banner, enriched table),
   PredictionIntervalBars redesign, ScenarioCard export icon.
8. **Auth robustness** — axios 15s timeout, interceptor safe on login/register
   pages, `skipMeRef` eliminates duplicate `/me` call, `setUser(null)` on
   catch, network error vs credential error differentiated in LoginPage.
9. **Scenario export API** (`GET /scenarios/{id}/export`) — server-side CSV
   with real dates from `model.results.decomposition`, dataset KPI name and
   frequency, one row per period. Frontend ScenarioCard now calls this
   endpoint directly instead of building XLSX client-side.
10. **Model download** — `save_meridian()` / `joblib.dump()` called after
    every successful training; `GET /runs/{run_id}/download` returns the file
    via `FileResponse`; Download button in RunDetail (trained runs only).
11. **Bruno tests** — added `Forecasting/13 Export Scenario.bru` (11 assertions
    including row-count integrity + sequential week check) and
    `MMM Models/17 Download Model.bru` (handles 200/404 both validated).
12. **Google Drive integrations module** (`app/*/integrations/`) — generic
    connector framework: `OAuthConnector` / `CredentialConnector` sibling
    interfaces in `services/integrations/base.py`, provider `registry.py`,
    Fernet `token_encryption.py`. Refresh tokens are encrypted at rest; OAuth
    `state` is a purpose-scoped JWT. Needs real Google OAuth creds in `.env`;
    returns 501 when unconfigured rather than breaking startup.
13. **Real pytest suite** (`pytest.ini`, `requirements-test.txt`,
    `tests/unit/`, `tests/integration/`) — 210 tests, all passing. Integration
    tests run the real app in-process against an isolated `mmm_optima_test`
    database (dropped at session end; never touches the dev DB).
14. **Scenario engine methodology upgrade** — closes 4 of the 5 gaps below:
    trend+seasonality baseline extrapolation, explicit per-period spend
    schedules (ramps), geometric adstock carry-over, long-horizon warning.
    Plus per-channel cost/price drift and channel weighting for `optimize()`.
    All non-spend assumptions live in a `ScenarioAssumptions` schema persisted
    **on the scenario**, so a scenario's numbers never depend on mutable
    global settings. `adstock_params` now flow from both runners into results.
15. **Post-review correctness pass** (this session) — see below.

16. **Google BigQuery integration + the browsable-provider abstraction.**
    Adding a second provider forced the generalisation the SOLID review
    flagged: browsing was hardcoded to Drive in the routes and controller.
    - `BrowsableConnector` (`services/integrations/base.py`) — a mixin,
      deliberately orthogonal to the auth shape, so a provider declares
      "listable/importable" without a write-only provider having to stub it.
      `RemoteResource` is flat: providers with a hierarchy (BigQuery's
      `dataset.table`) express it via `group` instead of each growing a tree.
    - Generic endpoints: `GET /integrations/{provider}/resources` and
      `POST /projects/{id}/import/provider/{provider}`, served by
      `controllers/integrations/browse_controller.py`. The Drive-specific
      routes still work but are marked deprecated.
    - `providers/_google_oauth.py` — shared Google OAuth plumbing (token
      exchange, userinfo, refresh). A new Google provider is now a scope list,
      a redirect URI and its own data methods.
    - `providers/bigquery.py` — reuses the same OAuth client. Browsing walks
      datasets then tables (bounded; BigQuery has no list-all-tables call).
      Import runs either `SELECT * FROM ... LIMIT MAX_ROWS` for a picked table
      or the user's own SQL, then normalises rows to CSV so the existing
      dataset import pipeline is reused untouched.
    - **`_assert_read_only` is load-bearing**: `jobs.query` needs the full
      `bigquery` scope even for a SELECT, so the granted token *can* write.
      That guard (SELECT/WITH only, single statement, DML/DDL rejected with
      string literals masked) is what actually prevents it. Don't relax it.
    - Frontend: the import modal derives its source list from
      `browsable && connected`, so a third provider needs no frontend change.
    - `IntegrationStatus` gained `browsable` / `resource_noun` — part of the
      contract the UI renders from, not incidental fields.

17. **Amazon S3 connector** (`providers/s3.py`) — the first
    `CredentialConnector`, and the test of whether the abstraction actually
    holds. It did: adding it touched **one new file plus two lines of
    `registry.py`**. No route, controller, schema or frontend change.
    - Proves the auth shape and browse shape are genuinely orthogonal — S3
      authenticates with an access key pair yet reaches the same generic
      `{provider}/resources` and `import/provider/{provider}` routes as the
      OAuth providers, because `BrowsableConnector` is a separate mixin.
    - The Settings UI needed nothing: it already renders `credential_fields`
      as data, and `summarize()` already read `access_key_id`.
    - **SigV4 is hand-rolled** (~60 lines) rather than pulling in boto3:
      botocore is large, synchronous (would need a thread-pool wrapper in an
      async codebase), and only two operations are needed. The justification
      is the test suite — the signer is checked against **AWS's own published
      test vectors** (List Objects, Bucket Lifecycle, and the signing-key
      derivation chain). Don't touch `_sign` without re-running those.
    - Credentials are stored as **one encrypted JSON blob** in
      `ConnectorResult.secret`, so the secret key is never split across an
      encrypted and a plaintext field, and `fetch_resource_csv` gets
      everything it needs to sign in one argument.
    - `validate_and_connect` does a real `ListObjectsV2` before storing, so
      bad keys fail in Settings rather than at first import. Error mapping is
      specific: a region mismatch reads the correct region out of S3's
      `x-amz-bucket-region` header and names it.
    - Buckets containing a dot fall back to path-style URLs (virtual-hosted
      style breaks TLS against `*.s3.region.amazonaws.com`).
    - **Not yet live-verified** — no AWS account has been connected. Same
      caveat that applied to BigQuery before 2026-08-28: the mocked tests
      prove the plumbing, not the wiring.

### Connections UX pass (2026-08-28)

Audit of all three providers' connect/import flows. The headline finding:
**the frontend was discarding every specific backend error message.** The
connectors produce genuinely actionable text ("Bucket 'x' lives in eu-west-3,
not us-east-1", "That secret access key doesn't match the access key ID",
"They need s3:ListBucket and s3:GetObject") and all three call sites replaced
it with a fixed generic string. `getErrorMessage` already existed and handles
FastAPI's string-or-array `detail`; it is now used for credential connect,
OAuth connect and disconnect. Don't reintroduce a hardcoded banner message —
the message is the connector's job, not the component's.

Also fixed: the connect-error banner never reset (a stale failure persisted
across providers); the credential modal never cleared, so a typed secret
survived Cancel and bled into the next provider's form; no required-field
validation, Enter-to-submit or reveal toggle on the secret field; optional
fields were unmarked; the OAuth return banner rendered raw ids
("google bigquery"); and the import modal's source buttons used
`flex-wrap`+`flex-1`, which reflows into uneven rows once a third provider
exists (now a fixed 2-column grid).

`CredentialField` gained `placeholder` and `help`, carried through
`CredentialFieldSchema` to the UI. This is deliberately part of the contract:
the form is rendered generically and cannot know what a valid AWS region or
Snowflake account identifier looks like, so guidance travels with the field.
Integration tests assert every S3 field ships both.

### BigQuery live verification (2026-08-28)

Connected for real and exercised end to end against Google's API. The
`bigquery` scope **was** granted (the trap that silently bit Drive), billing
is enabled, and `fetch_resource_csv` returns real CSV. One bug only a live
run could find:

- **Cross-project table import 403'd.** The table path submitted the query
  *job* to the table's own project instead of the connection's. A job is
  billed to whoever creates it and the user only has `bigquery.jobs.create`
  on their own project, so any table living elsewhere (a public dataset,
  another team's shared data) failed with "does not have bigquery.jobs.create
  permission". Same-project imports worked, which is why every mocked test
  passed. The job now runs in `options["project"]` while the FROM clause stays
  fully qualified. Verified live against `bigquery-public-data:samples.shakespeare`
  (100k rows) and covered by `TestJobProject`.
- Note the SQL path was always correct here — it took the project from
  `options` — so the two branches had silently diverged.
- **The SQL branch is live-verified too** (2026-08-30): `SELECT * EXCEPT (...)`,
  column aliases, `SUM`-style arithmetic across columns, and a `WHERE` date
  filter all import correctly, and the read-only guard accepts them. Rolling
  two channels into one at query time is the realistic reason to use SQL mode
  rather than the table picker — the mapping then follows the *aliases*, not
  the source columns.
- **Non-US datasets work without an explicit `location`** (verified 2026-08-29
  against an EU dataset, `mmm-optima:marketing_mix_modelling_data_sample`).
  `_run_query` sends no `location` on the initial `jobs.query` POST and relies
  on BigQuery inferring it from the fully-qualified `FROM` clause; the paging
  GET does pass `jobReference.location`, which is the call that actually
  requires it. Until now every live test had run against US data, so this was
  the last untested branch.
- **The picker hides `_`-prefixed datasets, and should.** Those are BigQuery's
  anonymous query-result caches (`_<hash>.anon<hash>`): they hold whatever a
  destination-less query returned, are excluded from `datasets.list` unless
  `all=true`, and expire in 24h. A user who runs a query instead of completing
  Create table ends up with data *only* there, sees it in the console, and
  reports that the app lists nothing — the app is right. Diagnose by listing
  with `all=true` and comparing against `list_resources()`.

### Correctness fixes applied after review (2026-08-23)

Found by reviewing the above work before commit; each has a regression test.

- **Adstock was double-counted.** Response curves are indexed by *raw*
  per-period spend and already embed the fit's carry-over, so multiplying
  spend by `Σ alpha^k` before `Hill()` inflated contribution/ROI/KPI by
  ~2-2.5x on every scenario and optimiser run. `_build_adstocked_series` now
  divides by the steady-state sum, making carry-over a pure *shape* effect: a
  flat schedule reproduces the curve exactly (verified against a live fit —
  ratio 1.0000 where the carry factor was 1.996), ramps still lag correctly.
- **`BayesianMMM.get_response_curves()` now scales to the channel's actual
  mean contribution**, matching how `MeridianRunner` builds its curves. Both
  runners now emit curves with identical semantics — previously the fallback
  runner's curves sat ~1/Σalpha^k too low.
- **Optimizer disagreed with its own reported scenario.** `optimize()` applied
  a carry-over multiplier that `simulate()` did not, and ignored the
  `adstock_carryover_enabled` toggle. Carry-over is now correctly absent from
  the steady-state objective; `optimal_total_kpi` and the `optimized`
  scenario agree to 0.000%.
- **Three Optimizer assumption controls were dead config.** `optimize()` never
  passed `start_date` to `simulate()`, so Baseline method, Growth %/yr and
  `min_seasonal_cycles_required` did nothing. Now threaded through from the
  controller (same bug class as the Create Model Run modal audit, item 5).
- **`cost_inflation_rate <= -1` crashed** with ZeroDivisionError/TypeError.
  Guarded in the engine and bounded (`gt=-1.0`) in the schema.
- **OAuth `state` was a full-privilege bearer token** — replayable as
  `Authorization: Bearer` for 10 minutes after passing through Google's
  servers, browser history and access logs. Tokens now carry a `purpose`
  claim; `get_current_user` accepts only `access`, the callback only
  `oauth_state`. Enforced in both directions, both tested.
- **Drive `KeyError` → 500** when consent returned no refresh token: now a
  400 "reconnect" message, also covering a rotated `SECRET_KEY`.
- Layering: `registry.py` no longer raises `HTTPException` (nothing under
  `app/services/` imports FastAPI now); `google_drive_controller` resolves its
  connector from the registry instead of constructing a module-level
  singleton. `file_id` is pattern-constrained and `quote()`d.
- Frontend: ramp no longer silently dropped when only one end is edited;
  imported spend schedules resample to the current `n_periods` instead of a
  raw 422; monthly/quarterly period lengths use true averages (365.25/12,
  /4) so generated dates don't drift into the wrong seasonal bucket; percent
  fields no longer redisplay as `3.0000000000000004`; the Create button is
  disabled once the warning banner shows (was double-POSTing).

### Design-system unification with the marketing site (2026-08-29)

Executed `MMM-Optima-Website/APP-THEME-MIGRATION.md` in its three parts. The
app and the site now share one token vocabulary, so a palette change is one
file in each repo rather than a sweep.

- **`frontend/src/index.css` is the single source of colour.** A `:root` block
  holds every value (surfaces, rules, text, petrol `--accent`, ochre
  `--signal`, semantics, `--ch-1..6`, chart furniture, faces, radii, motion);
  `@theme inline` maps them onto Tailwind's utility namespace. `grep -rE
  "#[0-9a-fA-F]{6}" src/` now returns **only** that block — 1,261 hardcoded
  hexes and ~500 Tailwind palette classes (indigo/red/amber/emerald/blue/
  slate) are gone. Do not reintroduce a literal colour anywhere in `src/`.
- **`--accent` and `--signal` are chrome, never a data series;** `--ch-1..6`
  is data, never chrome. The order of `--ch-*` is a checked colour-blind
  separation result — see `components/charts/series.ts`. Reordering it or
  adding a 7th hue breaks the check. `CH_COLORS` in both `constants.ts`
  files is now an alias of that array.
- **`--signal` is reserved** (marginal return, warnings, the one primary
  action). Two ochre things in one view means one is wrong.
- **`--control-border`, not `--line`, outlines an interactive control.**
  `--line` is a decorative hairline at 1.3:1 and fails SC 1.4.11 as a
  control boundary.
- Type: three faces loaded in `main.tsx` (Newsreader 500, Public Sans
  Variable, IBM Plex Mono 400/500). **Only those weights exist** — a
  `font-semibold` on a `font-mono` or `font-display` element synthesises.
  `font-display` is page titles only, and never under 18px.
- Type floor: 11px only for mono uppercase micro-labels, 12px for anything
  that forms a sentence. `text-[9px]` and `text-[10px]` are gone.
- Focus is one global unlayered `:focus-visible` rule. The per-component
  `focus:outline-none` + `focus:ring-*` pairs are deleted; do not re-add
  them, and use `focus-visible:` rather than `focus:` if a component ever
  needs its own treatment.
- Motion: one curve (`ease-instrument`), 180ms for paint, 280ms for
  movement, plus a `prefers-reduced-motion` guard. Only `transform` and
  `opacity` are animated — the four width-animated progress bars lost their
  transition rather than animating layout.
- **Known gap:** `npm run build` still fails on **35 pre-existing type
  errors** (Recharts v3 `Formatter` signatures, unused imports, two
  null-guards). Identical count before and after the migration — the theme
  work introduced none. `npx tsc --noEmit` and `npx vite build` are clean.

### Column mapping is picked, not typed (2026-09-05)

The dataset-import modal no longer asks the user to hand-write a
`column_mapping` JSON blob. The source is inspected server-side and its columns
are offered as pickers, pre-filled by auto-detection.

- **`POST /datasets/inspect`** (upload) and **`POST /integrations/{provider}/inspect`**
  (Drive / BigQuery table / BigQuery SQL / S3) return a `SourcePreview`:
  every column with its normalised `name`, its original `label`, an inferred
  dtype, samples, and a `suggested_mapping`. Neither route is project-scoped —
  inspection creates nothing.
- **`ColumnMapping`** (`app/schemas/data_management/mapping.py`) is now the gate
  every import passes through. `from_payload` / `to_parser_mapping` translate
  the nested wire shape losslessly in both directions, so an existing client's
  mapping is unchanged by the round trip — `bruno/Datasets/08` is kept as the
  regression test for exactly that.
- **`validate_against_header` closes a silent-success hole.** A typo'd media or
  KPI column used to return **201** with a phantom channel and zero data
  points: `parse_combined_wide` only ever required `date_col`, and skipped any
  column it could not find. It is now a 422 naming the column.
- **Inspection proposes nothing. Do not add a suggester back.** It returns the
  columns, their measured dtype, sample values and file-level warnings — and no
  `suggested_mapping`, no `suggested_role`, no detected frequency. An earlier
  version guessed roles from column names; that was removed on request, and the
  reasoning is worth keeping: whether `discount_spend` is a channel or a control
  is a *modelling* decision, a column name is not evidence enough to settle it,
  and a wrong guess becomes a channel nobody notices. Every role is selected in
  the picker. `bruno/Datasets/22` and `TestProposesNothing` both assert the
  response carries no proposal.
- The dtype **is** inferred, because it is measured by parsing values rather
  than read off a name, and a column that is only mostly numeric is reported as
  a proportion ("numeric in 198/200 sampled rows") with the offending values.
- **The geo picker is load-bearing.** The modal never exposed `geo_col`, so
  removing the JSON editor without it would have collapsed every multi-region
  file to one `national` series — silently, and with a bogus "daily" frequency
  as the day-gaps became 0.

#### Parser hardening that had to come first (same session)

Found by running the real parser, not by reading it. All four were live:

| Input | Was | Now |
|---|---|---|
| a row with one extra field | `AttributeError` → uncaught **500** | 422 naming the row |
| `1.234,56` / `1234,56` | `1.23456` / `123456.0` — **silent corruption** | parsed correctly; a genuinely ambiguous comma is refused |
| a literal `NA` in any cell | aborted the whole import | treated as missing (`NULL_TOKENS`) |
| `20240101`, BigQuery TIMESTAMP epochs | classified numeric, unimportable | parse as dates |

`normalize_header` now lives in `app/models/data_management/columns.py` — the
models layer, because the parser, the inspector and the mapping validator all
need the identical rule and a schema importing a service inverts the layering.
Parse errors carry row numbers.

**The JSON editor is still reachable, as an opt-in.** Settings -> Dataset ->
"Allow editing the column mapping as JSON" adds an *Edit JSON* tab beside the
pickers; the pickers are untouched and remain the default. It exists for the
shapes one-column-one-channel deliberately cannot express -- a channel carrying
both spend and impressions, a metric other than spend, or pasting a mapping you
already have. The JSON is seeded from the current picker selection (and re-seeds
until you edit it), and unlike the old textarea a syntax error is reported
instead of silently swallowed. The preference is browser-local
(`mapping/mappingPreferences.ts`), like the forecasting assumptions.

**Tests:** 375 pass (was 260). New: `tests/unit/data_management/` (CSV
primitives + inspection), `tests/unit/schemas/test_mapping_schema.py`,
`tests/integration/test_dataset_inspect_api.py` — which also carries the
suite's **first multipart CSV import tests**, a path that had no coverage at
all. Bruno `Datasets/22-24` cover inspect → selected mapping → import, plus
the typo'd-column 422. `tests/verification/verify_column_mapping_flow.py` walks
it against a live server (`MMM_BASE` overrides the port).

### Transformations / derived channels (2026-09-06)

The feature was demo-grade and had a better twin already in the codebase:
`ChannelPrior.adstock` / `.saturation` are bounded, validated and consumed by
**both** runners, so `enrich`'s `adstock` and `log` were a second, worse
implementation of the same idea — unbounded, unnormalised, in a controller,
untested, producing channels every run then filtered out.

**`app/services/data_management/transform_service.py`** — a registry of 11
transforms, each declaring its parameters, its maths, and how it interacts with
the model. The classification claims only what is arguable from first
principles; everything data-dependent is *measured* at preview time:

| `model_fit` | transforms | why |
|---|---|---|
| `duplicates_model` | adstock, hill, power, neg_exponential, log | competes with a curve both runners fit |
| `collinear_with_source` | zscore, normalize | affine maps cannot change Pearson *r*, so *r* = 1.0 — a theorem |
| `control_ready` | lag, moving_avg, share, diff | no structural objection; judge on measured correlation |

**The adstock bug worth remembering.** The old recursion was uncapped and
unnormalised, so the level ratio tends to **1/(1-α)** as the series lengthens —
2x at α=0.5, 10x at α=0.9, 20x at α=0.95. Every derived channel claimed several
times its own spend. (Measured 1.97x / 8.50x on a flat 60-period series and
1.83x / 4.62x on the shorter dummy dataset — the ratio is series-dependent, the
inflation is not.) It is now normalised **per
period** by the sum of the weights actually in the window:

```python
span = min(max_lag, t)
norm = sum(weights[: span + 1])
acc  = sum(weights[k] * values[t - k] for k in range(span + 1))
```

A whole-series `Σ αᵏ` normalisation is not enough — it leaves the ramp-in
periods short and still gave 0.848x at α=0.95. Per-period gives exactly 1.000x
at every α on a flat series. **This deliberately differs from
`bayesian_runner.apply_adstock`, which is unnormalised — and that is not a bug
there**: inside the runner beta absorbs the level and ROI is computed against
raw spend. A derived channel is *stored data a person reads as spend*, so its
level does matter. Same window, same decay, different normalisation.

**Validation is registry-driven.** `_validate_transform` in
`schemas/data_management/enrich.py` rejects unknown transforms, unknown param
*names* (an `alfa` typo used to be dropped in silence and run with the default),
non-numeric values, and out-of-range values **with the bound in the message**.
Division of labour: the schema layer **rejects** — an API that silently clamps
1.5 to 0.95 answers a question the caller did not ask — while
`TransformService.resolve_params` **clamps**, as a last line of defence for
internal callers.

**A derived channel is an artefact, not a channel.** It is created
`is_active: False`; it is excluded from `n_channels`, `total_spend`,
`StatsService` and the correlation matrix (where it put a ~1.0 cell against the
very channel it came from — arithmetic, not insight); and it is counted
separately as `n_derived_channels`. `enrich` validates the entire batch before
writing any of it, and refuses to derive from a derivative.

**In a run it is a CONTROL regressor, never media** — `resolve_derived_controls`
in `mmm_controller.py`. A media column needs to be dollars actually spent and no
transform preserves spend units (`lag(k)` discards the last k periods' spend
outright — 2% of a flat 60-period series, 17% of the short back-loaded one in
the review; the point is that it is not spend, not the percentage); in the
media slot the budget optimiser would allocate real money against adstocked
units. Controls have no ROI prior, no adstock, no Hill, and permit negatives.
Two consequences: **inclusion must be explicit** (`include` is absent-means-true
for real media, so reusing that default would have swept every derived channel
of every saved config into every re-fit — and `start_fitting` / `iterate_run`
replay stored configs unattended), and **no source auto-exclusion is needed**,
since a control sits alongside its source rather than replacing it. The resolver
is pure and separately unit-tested because **five** call sites reach
`_fit_model_background`.

**Two gates, and they mean the same thing they do for real media.** `is_active`
is the dataset-level "this column is available to modelling" (the eye toggle in
the dataset view); `include` is the run-level "use it in this fit". Both must
hold. `resolve_derived_controls` originally checked only `include`, which would
have made the eye toggle a control that visibly does nothing to a derived
channel — the dead-config failure this repo keeps rediscovering. Since a derived
channel is created inactive, using one is: activate it, then tick it in the run.

**The picker** is a *Control Variables* accordion in `CreateRunModal`,
deliberately separate from the media channel list — listed among the media
channels it would invite the assumption that it earns an ROI like its
neighbours. Each row shows its lineage (`lag(periods=2) of Google_Search`), and
the section explains the no-ROI/no-curve/no-optimiser consequence in words. When
a dataset has derived channels that are all switched off, the empty state says
so and points at the eye toggle rather than claiming there are none. Ticking one
emits `channel_priors[<id>] = { include: true }` and **nothing else** — adstock,
saturation and an ROI prior would be meaningless config on a control, and a
future reader of the stored run would have to work out they were never used.

`tests/verification/verify_derived_control_in_run.py` proves the whole chain
live: it takes the config the API actually *persisted* and feeds it to the real
loader, asserting the derived series lands in `control_data`, is absent from the
media tensor and the ROI name map, and carries the source's values shifted by
two periods. Stopping at "the run stored my config" is exactly how the four dead
fields in this same modal went unnoticed. It creates the run with
`auto_fit=false`, so it costs no HMC.

**New endpoints.** `GET /transformations` is the catalog the UI renders itself
from — a transform added to the registry appears in the picker with working,
correctly-bounded controls and no frontend change, the same contract that lets a
new connector appear in Settings. `POST /datasets/{id}/transform/preview`
returns both series, the level ratio, and the **measured** correlation with the
source. It creates nothing, and it is the honest home for the `duplicates_model`
transforms: worth looking at, not worth storing.

**Frontend.** `EnrichModal` is now catalog-driven and two-column, with a live
before/after chart that redraws as a parameter moves, the three numbers worth
reading (level, correlation, periods), the model-safety verdict, and per-channel
name editing with a collision check. The old modal exposed 4 of the 11
transforms from a hardcoded list and let α reach 1.0 — a cumulative running
total, labelled "infinite memory". `TransformParamControls` builds a slider,
stepper or checkbox from each parameter's `kind` and bounds.

**Live verification found what the tests did not:** `n_derived_channels` was
being written to Mongo but was missing from `DatasetResponse`, so the API
answered `None`. The integration test asserted `n_channels` was unchanged and
never noticed. Same run found `delete_channel` recounting `n_channels` *without*
the derived filter, putting the derived channels straight back the moment one
was deleted. Both now have regression tests.
`tests/verification/verify_transformations.py` is the script.

**Tests:** +47 unit (`tests/unit/data_management/test_transform_service.py`),
+19 integration (`test_transformations_api.py`), +12 unit / +7 integration for
the run wiring (`test_derived_controls.py`,
`test_derived_channels_in_runs.py`). Bruno `Datasets/25-27` cover the catalog,
preview and parameter rejection; `11 Enrich` was rewritten (its old assertion
that `n_channels` increases is now exactly the wrong behaviour).

**Gotchas.** `ndarray.ptp()` was removed in NumPy 2 — use `np.ptp(arr)`; the
method form fails only at runtime, and inside `_fit_model_background` that
surfaces as a failed run rather than an error. And the integration suite cannot
be run concurrently with itself: every process shares `mmm_optima_test` and the
`_clean_db` fixture wipes collections between tests, so two pytest runs produce
a spray of unrelated failures and errors.

## Next up

- **`MMM-MATURITY-ROADMAP.md`** — the ordered list of what separates this from
  an MMM platform an expert would trust: out-of-sample validation (nothing
  currently reports holdout error), CI, geo-hierarchical fitting, experiment
  calibration, real posterior intervals. Written up as a paste-into-an-agent
  brief at the repo root.
- **Insights page audit** — not touched at all across any session; the
  decomposition data is stored and rich but the UI is largely a stub.
- **Retrain/iterate flow audit** — verify config changes actually re-fit.
- **Extend Table.tsx** to remaining hand-rolled tables app-wide.
- **model_store cleanup on run delete** — deleting a run leaves an orphaned
  `.binpb`/`.joblib` on disk; add `Path(doc.model_file_path).unlink()` in
  `delete_scenario` equivalent for runs.
- **Retire the deprecated Drive-specific endpoints** (`/integrations/
  google_drive/files`, `/projects/{id}/import/google-drive`) once nothing
  calls them — the generic `{provider}` routes supersede both.
- Production-readiness backlog below.

## Forecasting scenario engine — methodology gaps

Simplifications of the "no re-fit, replay stored response curves"
architecture (`app/services/forecasting/scenario_engine.py`).

**Resolved** (see status item 14):

1. ~~Baseline is flat~~ — `_extrapolate_baseline()` now does linear trend +
   calendar-bucketed seasonal index when ≥ `min_seasonal_cycles_required`
   cycles of history exist, flat fallback otherwise, with a forward-looking
   `baseline_growth_rate` layered on either way.
2. ~~Spend forced steady-state~~ — `spend_schedule` gives explicit per-period
   spend, validated against `n_periods`.
3. ~~No adstock carryover~~ — geometric carry-over, seeded from real
   historical tail spend. **Normalised by `Σ alpha^k`** — the curves already
   embed the fit's adstock, so this is a shape effect, not a level shift.
   Don't "fix" that normalisation without re-reading the note in
   `_build_adstocked_series`; removing it re-introduces a ~2x overstatement.
5. ~~10-year horizons with no warning~~ — `long_horizon_warning` fires past
   `long_horizon_warning_multiplier` × historical periods.

**Still open:**

4. **Prediction intervals are a CV-scaling heuristic**, not real posterior
   propagation. Raw posterior draws aren't retained post-hoc. Genuinely
   deferred — fixing it means persisting draws at training time.
6. **The two baseline paths aren't level-consistent.** `flat` derives from
   `baseline["mean"] / n_hist`, `trend_seasonal` from
   `mean(decomp[].baseline) + trend + seasonal` — independent estimates, so
   toggling Baseline method shifts the *level*, not just the shape, and two
   scenarios differing only by that toggle aren't strictly comparable.

## Production-readiness backlog

0. ~~`npm run build` carried 35 type errors~~ — **done (2026-09-05)**: now
   zero. Four were real (a null-deref the `!` was hiding in `RunDetail`'s IIFE,
   an untyped `ChartPanel` generic, a `Promise<AxiosResponse>` where
   `Promise<void>` was declared, five dead symbols); the other 17 were Recharts
   v3 widening `Tooltip formatter` to
   `(value: ValueType, ...) => ReactNode | [ReactNode, ReactNode]`, which no
   longer accepts a narrow `(v: number) => [string, string]`. Rather than 17
   casts, `components/charts/tooltipFormatter.ts` adapts once — so "these
   series are numeric" is asserted in one place and a non-numeric series
   yields NaN there instead of throwing from whichever chart is on screen.
   **Keep this at zero**; it is the only thing standing between the repo and a
   CI typecheck gate (item 10).
1. ~~Add real pytest suite~~ — **done**: 160 tests in `tests/unit` +
   `tests/integration`. Run with `.venv/Scripts/python -m pytest tests/unit
   tests/integration`. (`tests/run_tests.py` E2E + Bruno still exist.)
2. Replace `BackgroundTasks` with a durable job queue (Celery + Redis).
3. Retire legacy collections (`ModelDataset`, `Forecast`, `Optimization`).
4. Formalize ad-hoc fields (`MMModel.results`, `dataset_id`) into Pydantic schemas.
5. Add RBAC (currently ownership-only, single-tenant-per-user).
6. Fix `SECRET_KEY` default (`"change-me"`) before any deployment. Note it now
   also derives the Fernet key for stored integration tokens — rotating it
   invalidates every stored refresh token (handled: users get a "reconnect"
   message, not a 500).
7. Add structured logging + error-handling middleware (unhandled exceptions
   currently leak stack traces to clients). Would also catch the remaining
   raw-500 paths in the Drive provider.
8. Add rate limiting on auth/API endpoints (brute-force risk).
9. `BayesianMMM.get_diagnostics()` reports fake perfect MCMC convergence;
   only `inference_method` distinguishes it from real HMC diagnostics.
10. No CI pipeline (no GitHub Actions, no automated test runs on PR) — now
    that a real suite exists, this is the cheapest big win left.
11. ~~`SettingsPage` read-only stub~~ — **done**: profile + password edit
    wired through `authApi.updateProfile` / `changePassword`, with tests.
12. `model_store/` files not cleaned up on run delete (orphaned files
    accumulate). The directory is now gitignored (`.gitkeep` retained).
13. ~~No MongoDB indexes~~ — **done**: indexes defined in
    `app/core/database.py`, including a unique `(user_id, provider)` on
    `integration_connections`.
14. No API response caching (expensive ROI summaries re-computed on every navigation).
15. No refresh token mechanism (JWT expiry behavior untested).
16. No error boundaries in React (component crash takes down the whole page).
17. CORS in production — currently allows all origins; restrict before deploy.
18. Drive access tokens are re-minted on every call (two round-trips per
    operation) and each call opens a fresh `httpx.AsyncClient` — cache the
    token for its ~1h life and share one client.
19. Fernet key is a bare SHA-256 of `SECRET_KEY`. Acceptable (config enforces
    ≥32 chars of entropy) but HKDF with domain separation would be cleaner.

## Dev environment notes

- Backend: `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
  (or `--reload`). MongoDB runs as a native Windows service on 27017.
- Frontend: `cd frontend && npm run dev` — Vite proxy to port 8000.
  May pick 5174/5175 if 5173 is taken; check before assuming port.
- `google-meridian` IS installed in `.venv` — real HMC runs by default.
  To test BayesianMMM fallback, import and call `.fit()` directly in a
  script (not through the live API).
- **`npx tsc --noEmit` in `frontend/` is a no-op — do not trust it.** The root
  `tsconfig.json` is a solution file (`"files": []` + references), so bare
  `tsc` compiles nothing and reports success on a file with a deliberate type
  error. **`npm run build` (`tsc -b`) is the only real typecheck**; keep its
  error count at zero.
- **Tests**: `.venv/Scripts/python -m pytest tests/unit tests/integration`
  (~60s, 160 tests). Integration tests need MongoDB running; they use an
  isolated `mmm_optima_test` DB and drop it at the end, so they never touch
  dev data. `tests/run_tests.py` — older full E2E script.
  `tests/verification/` — ad-hoc live-verification scripts (register
  throwaway user, hit API, assert, delete).
- Prefer live verification over static review for "is X wired correctly" — it
  caught all 4 dead-config bugs in the Create Model Run modal, and the
  Optimizer assumptions panel repeated the same mistake later. When a config
  field is added, check it changes the *output*, not just that it reaches the
  request body.
- For analytics changes, sanity-check against a real fit rather than reasoning
  about the maths in isolation: fit a small `BayesianMMM` on synthetic data,
  then assert `simulate()` at historical mean spend reproduces the model's own
  contribution. That check is what surfaced the adstock double-count.
- **Google Drive integration setup.** Needs `GOOGLE_CLIENT_ID`/`SECRET` in
  `.env` (button stays disabled until `is_configured()` is true), the Drive
  API enabled, and yourself on the OAuth consent screen's **Test users** list
  while the app is unpublished (otherwise `403 access_denied`).
  **The subtle one:** `drive.readonly` is a *restricted* scope — Google drops
  it unless it's registered under consent-screen **Data access**, and shows it
  as a checkbox the user can decline. Consent still succeeds either way, so
  the connection looks healthy until the first Drive call 403s with
  `insufficientPermissions`. The stored token is permanently scope-limited:
  you must **disconnect and reconnect**, ticking the Drive box. Diagnose with
  `PYTHONPATH=. .venv/Scripts/python tests/verification/verify_drive_listing.py`
  — it prints granted-vs-requested scopes and compares the app's query against
  a shared-drives one and an unfiltered one. Only `text/csv` and native Sheets
  are listed; `.xlsx` never appears.
- **Google BigQuery integration setup.** Same OAuth client as Drive, but
  needs its own Cloud Console setup: the **BigQuery API** enabled,
  `GOOGLE_BIGQUERY_OAUTH_REDIRECT_URI` registered **verbatim** as a second
  redirect URI (Google matches exactly - `127.0.0.1` and `localhost` are
  different hosts), and `.../auth/bigquery` registered under **Data access**.
  Two failure modes Drive doesn't have: listing works without billing but
  `jobs.query` does **not** (a free-tier `SELECT` still 403s "billing not
  enabled"), and the API is enabled *per GCP project*. Diagnose with
  `PYTHONPATH=. .venv/Scripts/python tests/verification/verify_bigquery_listing.py`
  - it walks stored token -> granted-vs-requested scopes -> projects.list ->
  `list_resources()` -> `fetch_resource_csv()` -> the read-only guard, stopping
  at the first break and naming the fix. Steps 4-5 call the connector itself,
  so it verifies the app's wiring rather than a parallel reimplementation.
- `model_store/` — exists at project root; contains `.binpb`/`.joblib` files
  for runs trained after the model download feature was added (2026-07-24).
  **Gitignored** (`model_store/*` with `!.gitkeep`) — these are local training
  artifacts, not source.
