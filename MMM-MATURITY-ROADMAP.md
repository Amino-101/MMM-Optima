# Prompt: bring MMM-Optima up to enterprise MMM standard

Paste a single Part below into an agent working in this repo. **Do not paste the whole
file** — each part is a separate piece of work with its own risk, and Part 1 changes the
shape of every tensor in the model.

The parts are in value order, not difficulty order. Part 2 is the cheapest and Part 1 is
the most valuable.

Every claim below was verified by running the code, not by reading it. File and line
references are from the state of the repo on 2026-09-06 and may drift — re-check them
before trusting one.

---

## What this is fixing

The platform is good engineering: a clean routes → controllers → services layering, a
real 279-test suite, a provider abstraction where adding S3 cost one file and two lines,
prior schemas with genuine bounds, and a `get_diagnostics` that returns `None` rather
than fabricating R-hat for a MAP fit. That last instinct is the one an MMM practitioner
respects.

What it is *not* yet is a defensible MMM product. Three gaps decide that, and all three
are invisible from the UI:

1. the model **throws geo away** before fitting;
2. nothing is **calibrated against an experiment**;
3. every accuracy figure shown to the user is **in-sample**.

An experienced practitioner finds all three inside an hour. Until they are closed, the
numbers this app produces cannot be defended in front of a CFO — however good the code
around them is.

---

# Part 1: Fit the model on geo, not on a national aggregate

**This is the single highest-value change in the codebase.**

## The problem

Geo is captured at every level and discarded at the last moment.

* `DataPoint.geo` exists (`app/models/data_management/data_point.py:16`).
* `Dataset.geos` and `Dataset.populations` exist (`dataset.py:31-32`).
* `DummyDataService` builds genuinely multi-geo, population-weighted data
  (`dummy_data_service.py:269`), and real datasets carry it — `['US-East', 'US-West']`.

Then the fit collapses it:

```python
# app/controllers/mmm_model/mmm_controller.py — KPI summed across geos
{"$group": {"_id": "$date", "value": {"$sum": "$value"}}}
media_data: Dict[str, np.ndarray] = {ch_id: np.zeros(T) for ch_id in ch_id_to_name}
```

```python
# app/services/mmm_model/meridian_runner.py — n_geos hardcoded to 1
builder.with_kpi(self._kpi.reshape(1, T))
media_nd = self._raw_spend.reshape(1, T, n_ch)
```

Meridian's tensors are `(n_geos, n_times, n_channels)`. The app always passes `1`.

`Dataset.populations` is **written by the dummy generator and never read by anything** —
the field exists for precisely this purpose and has been waiting.

## Why it matters

Geo-hierarchical modelling with partial pooling is Meridian's headline capability and the
main reason to accept its complexity. Pooling across regions is what produces stable
channel estimates when national history is short — the usual case, since most advertisers
have two or three years of weekly data, i.e. ~150 observations for a model with dozens of
parameters. Collapsing to national throws away the cross-sectional variation that
identifies the coefficients.

Concretely, a national model on 150 weeks gives wide, unstable ROIs that swing between
refits. That instability is what destroys trust in an MMM programme.

## What to do

- Return `media_data` and `kpi` shaped `(n_geos, n_times)` / `(n_geos, n_times, n_channels)`,
  ordered by a single canonical geo list derived from `Dataset.geos`.
- Feed `Dataset.populations` to Meridian's population argument so pooling is weighted by
  audience rather than treating a small market as equal to a large one.
- Keep a **national fallback** for datasets with one geo — do not force a hierarchy onto
  data that has none.
- `BayesianMMM` is the harder half: it is currently a flat design matrix
  (`bayesian_runner.py:135-144`). Either give it a pooled random-effect per geo, or make
  it explicit that the fallback is national-only and say so in the run's diagnostics.
  **Do not silently let the two backends model different things** — that is worse than
  the current state.
- `ChannelROI` and the decomposition need a geo dimension, or an explicit statement that
  they are the pooled national view.

## How to verify

- Fit the same dataset national vs geo-hierarchical; the geo fit should produce
  **narrower** credible intervals on channel ROI. If it does not, pooling is not working.
- Refit twice with different seeds. Geo estimates should move less than national ones.
- A single-geo dataset must produce identical results to today.

---

# Part 2: Report out-of-sample accuracy

**Cheapest credibility win in the repo. Probably a day.**

## The problem

Every fit metric is computed on the data the model was fitted to:

```python
# app/services/mmm_model/bayesian_runner.py:251-262
kpi = self._kpi
pred = self._kpi_pred            # same rows the fit used
r2 = 1.0 - ss_res / ss_tot
```

There is no train/test split anywhere in `app/services/mmm_model/`. So "R² = 0.94" in the
UI means the model reproduces its own training data — which a saturated MMM will always
do. The first question any practitioner asks is *"what is the holdout MAPE?"* and today
there is no answer.

## What to do

- Add a **time-based holdout** — the last N periods, never a random split; random splits
  leak future information into the past and are meaningless for a time series.
- Report `r_squared`, `mape`, `nrmse` for **both** in-sample and holdout, labelled
  distinctly. Never show a bare "R²" again.
- Add rolling-origin backtesting: refit at several cut points and report the
  distribution of holdout error. This is what shows whether the model is stable or just
  lucky on one split.
- Surface holdout error in `RunDetail` beside the existing fit metrics, and make the
  in-sample figure visibly the *less* important number.
- Consider gating: a run whose holdout MAPE is far worse than in-sample is overfitted,
  and the UI should say so rather than presenting the ROI table as fact.

## How to verify

- On the synthetic dataset with known ground truth (`DummyDataService` has it), holdout
  error should be close to the noise level it was generated with.
- Deliberately overfit — many channels, few periods — and confirm in-sample R² stays high
  while holdout error blows up. If both stay high, the split is leaking.

---

# Part 3: Calibrate against experiments

**This is what makes the numbers defensible to a CFO.**

## The problem

Nothing in `app/` matches `calibrat`, `geo_lift`, `lift_test` or `incrementality`. There
is no way to tell the model "we ran a geo holdout on Meta last quarter and measured an
incremental ROI of 2.3".

Without that anchor, priors do all the work. Two analysts with different priors get
different ROIs from the same data and neither can say who is right. Every serious MMM
practice resolves this by calibrating to incrementality experiments — it is the accepted
answer to "why should I believe your model over my last A/B test?"

## What to do

- A first-class **Experiment** entity: channel, date window, measured incremental
  lift, confidence interval, method (geo holdout / conversion lift / PSA).
- Feed it to Meridian's ROI calibration (`roi_calibration_period` and a tightened ROI
  prior for the calibrated channel and window).
- Show calibrated vs uncalibrated ROI side by side in Insights. The gap between them is
  itself the interesting number — it tells you how much the model is leaning on priors.
- Flag channels with **no** experiment as lower-confidence in the ROI table.

## How to verify

- Calibrating a channel should pull its posterior ROI toward the experimental value and
  **narrow** its interval.
- A calibration that contradicts the data should widen the posterior or shift the
  baseline, not silently win. Check what Meridian actually does before claiming either.

---

# Part 4: Real prediction intervals

## The problem

Forecast intervals are a coefficient-of-variation heuristic, not propagated posterior
uncertainty:

```python
# app/services/forecasting/scenario_engine.py:520-523
cv_low = m.roi_p5 / m.roi_mean
cv_high = m.roi_p95 / m.roi_mean
...
cv_low, cv_high = 0.7, 1.3     # <- a literal fallback when ROI quantiles are missing
```

`CLAUDE.md` is honest that this is a heuristic (methodology gap 4), which is good. But a
scenario's interval is presented to the user with the same visual weight as the point
estimate, and `0.7, 1.3` is a guess wearing the costume of a credible interval.

## What to do

- Persist posterior draws at training time — the blocker `CLAUDE.md` already identifies.
  Storage is the real cost; consider thinning to a few hundred draws rather than
  retaining everything.
- Propagate draws through the scenario simulation so intervals come from the posterior.
- Until then, **label the heuristic in the UI**. A user cannot currently tell a
  propagated interval from `0.7, 1.3`.

---

# Part 5: Production hardening

Mostly already in `CLAUDE.md`'s backlog and broadly accurate. Re-verify before starting —
at least one item is stale: backlog 9 claims `BayesianMMM.get_diagnostics()` fakes MCMC
convergence, but it now correctly returns `None` for every HMC field
(`bayesian_runner.py:264-279`).

**Correctness and data integrity**
- `delete_project` deletes only the project document
  (`projects_controller.py:112`) — every dataset, channel, data point, KPI point and
  control it owned is orphaned forever. Same class as the known `model_store` leak.
- Derived-channel spend inflates `total_spend` (`data_controller.py:762`) and
  `n_channels` (`:898`); `StatsService` and `ExportService` do not filter it either.
- Nothing gates results on convergence. `converged` is surfaced but a non-converged run
  still presents its ROI table as fact.

**Security**
- `SECRET_KEY` defaults to `"change-me"` and also derives the Fernet key for stored
  integration tokens.
- No RBAC — ownership-only, single tenant per user.
- No rate limiting on auth.
- CORS allows all origins.
- Unhandled exceptions leak stack traces to clients.

**Operations**
- `BackgroundTasks` for model fitting: a server restart loses an in-flight run with no
  record. Needs a durable queue.
- **No CI.** With `npm run build` now at zero type errors and 279 tests passing, a
  workflow running both is roughly fifteen lines and is the cheapest thing on this list.
- No structured logging, no request ids, no way to reconstruct what a run did.
- No reproducibility record: nothing captures library versions or a data hash alongside a
  run, so "why did the number change?" is unanswerable.

---

## Suggested order

1. **Part 2** — a day, immediately changes what the app claims about itself.
2. **CI** from Part 5 — protects everything after it.
3. **Part 1** — the big one; do it when there is room to do it properly.
4. **Part 3** — needs Part 1 first, since geo experiments calibrate a geo model.
5. **Part 4**, then the rest of Part 5.

## Ground rules for whoever picks this up

- **Verify before trusting this document.** It was accurate when written; the repo moves.
- `npx tsc --noEmit` is a **no-op** in `frontend/` — the root tsconfig is a solution file
  with `"files": []`. Only `npm run build` (`tsc -b`) typechecks. Keep its error count at
  zero.
- Run `.venv/Scripts/python -m pytest tests/unit tests/integration` before and after.
  Integration tests need MongoDB and use an isolated `mmm_optima_test` database.
- Prefer live verification over static review — see the notes in `CLAUDE.md`. Every real
  bug found in this codebase was found by running the code, never by reading it.
- When a number changes, prove it numerically in the commit message. "Adstock at α=0.9
  returned 4.62× its source and now returns 1.000×" is worth more than any prose.
