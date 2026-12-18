"""Integration tests for MMM model run creation, training, and results.

BayesianMMM is forced for the whole integration suite (see conftest.py's
force_bayesian_backend fixture) so these run in seconds. Real Meridian HMC
is covered separately by tests/verification/*.py against a live server.
"""
from __future__ import annotations

import pytest

from app.services.data_management.dummy_data_service import DEFAULT_CHANNELS

pytestmark = pytest.mark.integration


class TestCreateAndTrain:
    async def test_auto_fit_trains_synchronously_under_the_asgi_transport(self, trained_run):
        # The `trained_run` fixture itself asserts status == "trained";
        # this test documents/locks in that background-task behavior.
        assert trained_run["status"] == "trained"

    async def test_missing_dataset_id_rejected(self, client, auth_headers, project):
        resp = await client.post(
            f"/projects/{project['id']}/runs",
            json={"name": "No dataset", "dataset_id": "000000000000000000000000", "auto_fit": True},
            headers=auth_headers,
        )
        # Either rejected outright, or accepted then fails async -- either
        # way it must never silently report "trained".
        if resp.status_code == 202:
            run_id = resp.json()["id"]
            follow = await client.get(f"/runs/{run_id}", headers=auth_headers)
            assert follow.json()["status"] in ("failed", "pending", "training")
        else:
            assert resp.status_code in (404, 422)

    async def test_auto_fit_false_stays_pending_until_fit_is_called(self, client, auth_headers, project, dataset):
        resp = await client.post(
            f"/projects/{project['id']}/runs",
            json={"name": "Manual fit", "dataset_id": dataset["id"], "auto_fit": False},
            headers=auth_headers,
        )
        assert resp.status_code == 202
        run_id = resp.json()["id"]
        follow = await client.get(f"/runs/{run_id}", headers=auth_headers)
        assert follow.json()["status"] == "pending"

        resp = await client.post(f"/runs/{run_id}/fit", headers=auth_headers)
        assert resp.status_code == 202
        follow = await client.get(f"/runs/{run_id}", headers=auth_headers)
        assert follow.json()["status"] == "trained"


class TestResultsShape:
    async def test_fit_metrics_are_well_formed(self, client, auth_headers, trained_run):
        resp = await client.get(f"/runs/{trained_run['id']}/results", headers=auth_headers)
        assert resp.status_code == 200
        results = resp.json()
        fm = results["fit_metrics"]
        assert 0.0 <= fm["r_squared"] <= 1.0
        assert fm["mape"] >= 0
        assert fm["rmse"] >= 0

    async def test_channel_roi_contribution_shares_are_bounded(self, client, auth_headers, trained_run):
        resp = await client.get(f"/runs/{trained_run['id']}/results", headers=auth_headers)
        channel_roi = resp.json()["channel_roi"]
        assert len(channel_roi) == 6
        total_contribution_pct = sum(c["contribution_pct"] for c in channel_roi)
        assert total_contribution_pct <= 100.5  # media can't explain more than 100% of KPI
        for c in channel_roi:
            assert c["roi_p5"] <= c["roi_mean"] <= c["roi_p95"]

    async def test_diagnostics_honestly_report_map_laplace(self, client, auth_headers, trained_run):
        resp = await client.get(f"/runs/{trained_run['id']}/diagnostics", headers=auth_headers)
        assert resp.status_code == 200
        diag = resp.json()
        assert diag["inference_method"] == "map_laplace"
        assert diag["rhat_max"] is None  # no fabricated MCMC diagnostics for a non-MCMC fit

    async def test_response_curves_cover_every_channel_and_are_monotonic(self, client, auth_headers, trained_run):
        resp = await client.get(f"/runs/{trained_run['id']}/response-curves", headers=auth_headers)
        assert resp.status_code == 200
        curves = resp.json()
        assert len(curves) == 6
        for curve in curves:
            responses = [p["response"] for p in curve["points"]]
            assert all(b >= a - 1e-6 for a, b in zip(responses, responses[1:]))
            assert 0 <= curve["saturation_pct"] <= 100

    async def test_adstock_params_cover_every_channel_with_valid_ranges(self, client, auth_headers, trained_run):
        resp = await client.get(f"/runs/{trained_run['id']}/results", headers=auth_headers)
        params = resp.json()["adstock_params"]
        assert len(params) == 6
        for p in params:
            assert 0.0 <= p["alpha"] <= 1.0
            assert p["max_lag"] > 0

    async def test_results_404_before_training(self, client, auth_headers, project, dataset):
        resp = await client.post(
            f"/projects/{project['id']}/runs",
            json={"name": "Untrained", "dataset_id": dataset["id"], "auto_fit": False},
            headers=auth_headers,
        )
        run_id = resp.json()["id"]
        resp = await client.get(f"/runs/{run_id}/results", headers=auth_headers)
        assert resp.status_code == 409


class TestChannelExclusion:
    async def test_include_false_excludes_channel_from_trained_results(self, client, auth_headers, project, dataset):
        resp = await client.get(f"/datasets/{dataset['id']}/channels", headers=auth_headers)
        channels = [c for c in resp.json() if not c["is_derived"]]
        excluded = channels[0]

        resp = await client.post(
            f"/projects/{project['id']}/runs",
            json={
                "name": "Exclusion test", "dataset_id": dataset["id"], "auto_fit": True,
                "config": {
                    "profile": "quick",
                    "channel_priors": {excluded["id"]: {"include": False}},
                },
            },
            headers=auth_headers,
        )
        run_id = resp.json()["id"]
        resp = await client.get(f"/runs/{run_id}/results", headers=auth_headers)
        results = resp.json()
        assert results["status"] == "trained"
        roi_ids = {c["channel_id"] for c in results["channel_roi"]}
        roi_names = {c["channel_name"] for c in results["channel_roi"]}
        assert excluded["id"] not in roi_ids
        assert excluded["name"] not in roi_names
        assert len(results["channel_roi"]) == 5


class TestGroundTruthRecovery:
    """The single strongest correctness proof at the API level: generate a
    dataset with KNOWN true ROI per channel, train through the real
    create-run -> fit -> results HTTP path, and confirm the recovered
    values are directionally correct. This is what "delivers actual
    values" means for the full stack, not just the isolated engine."""

    async def test_recovered_roi_ranks_channels_in_the_right_order(self, client, auth_headers, project):
        true_roi_by_name = {c["name"]: c["true_roi"] for c in DEFAULT_CHANNELS}

        resp = await client.post(
            f"/projects/{project['id']}/dummy",
            json={"n_periods": 104, "seed": 42},  # deterministic + enough history to identify 6 channels
            headers=auth_headers,
        )
        dataset = resp.json()

        resp = await client.post(
            f"/projects/{project['id']}/runs",
            json={"name": "Ground truth run", "dataset_id": dataset["id"], "auto_fit": True,
                  "config": {"profile": "quick"}},
            headers=auth_headers,
        )
        run_id = resp.json()["id"]

        resp = await client.get(f"/runs/{run_id}/results", headers=auth_headers)
        results = resp.json()
        assert results["status"] == "trained"

        recovered = {c["channel_name"]: c["roi_mean"] for c in results["channel_roi"]}

        # Highest true-ROI channel (Google_Search, 3.0) should recover a
        # higher ROI than the lowest true-ROI channel (Programmatic_Display, 1.2).
        best_name = max(true_roi_by_name, key=true_roi_by_name.get)
        worst_name = min(true_roi_by_name, key=true_roi_by_name.get)
        assert recovered[best_name] > recovered[worst_name], (
            f"expected {best_name} (true ROI {true_roi_by_name[best_name]}) to recover higher "
            f"than {worst_name} (true ROI {true_roi_by_name[worst_name]}); "
            f"got {recovered[best_name]} vs {recovered[worst_name]}"
        )

        # Rank correlation across ALL channels, not just the extremes.
        names = list(true_roi_by_name)
        true_ranks = {n: r for r, n in enumerate(sorted(names, key=lambda n: true_roi_by_name[n]))}
        recovered_ranks = {n: r for r, n in enumerate(sorted(names, key=lambda n: recovered[n]))}
        # Spearman-style: how many pairs are ordered consistently between true and recovered.
        concordant = sum(
            1
            for a in names for b in names
            if a != b and (true_ranks[a] < true_ranks[b]) == (recovered_ranks[a] < recovered_ranks[b])
        )
        total_pairs = len(names) * (len(names) - 1)
        # 0.5 = chance. BayesianMMM's adstock/saturation shape params are
        # fixed from config (only the linear ROI coefficients are actually
        # estimated), and the 6 channels' spend is realistically correlated
        # (shared seasonal budget cycles) -- perfect ranking isn't expected,
        # but recovery should be clearly better than random.
        assert concordant / total_pairs >= 0.55, "recovered ROI ranking is no better than chance vs ground truth"


class TestDownload:
    async def test_download_returns_a_file_only_after_training(self, client, auth_headers, project, dataset):
        resp = await client.post(
            f"/projects/{project['id']}/runs",
            json={"name": "Download test", "dataset_id": dataset["id"], "auto_fit": False},
            headers=auth_headers,
        )
        run_id = resp.json()["id"]

        resp = await client.get(f"/runs/{run_id}/download", headers=auth_headers)
        assert resp.status_code == 404  # not trained yet

        await client.post(f"/runs/{run_id}/fit", headers=auth_headers)
        resp = await client.get(f"/runs/{run_id}/download", headers=auth_headers)
        assert resp.status_code == 200
        assert len(resp.content) > 0
        assert resp.headers["content-type"] == "application/octet-stream"
        # The filename carries the real extension rather than an assumed one.
        assert ".joblib" in resp.headers.get("content-disposition", ""), resp.headers
        # Retraining replaces the file behind this URL — and can change its
        # format. A cached copy is indistinguishable from a retrain that did
        # nothing, which is exactly how this was reported.
        assert "no-store" in resp.headers.get("cache-control", ""), resp.headers

    async def test_a_failed_save_says_why_instead_of_advising_a_retrain(
        self, client, auth_headers, trained_run, _test_db_connection,
    ):
        """Saving is deliberately non-fatal, so a run can be TRAINED with no file.

        For months every Meridian run was in exactly that state — `save_meridian`
        lives behind meridian's optional `[schema]` extra and raised ImportError
        at call time, which the caller caught and logged. The endpoint then told
        the user to "retrain to generate one", advice that could not possibly
        work, and the frontend swallowed even that. The reason is now recorded on
        the run and returned.
        """
        from bson import ObjectId

        await _test_db_connection["mmm_models"].update_one(
            {"_id": ObjectId(trained_run["id"])},
            {"$set": {
                "model_file_path": None,
                "model_save_error": "ImportError: Schema dependencies not found.",
            }},
        )
        resp = await client.get(f"/runs/{trained_run['id']}/download", headers=auth_headers)
        assert resp.status_code == 404
        detail = resp.json()["detail"]
        assert "Schema dependencies not found" in detail
        assert "retrain" not in detail.lower() or "same error" in detail.lower()

    async def test_a_run_with_no_file_and_no_recorded_reason_still_explains_itself(
        self, client, auth_headers, trained_run, _test_db_connection,
    ):
        # Runs trained before the export feature: no path, no reason. Retraining
        # genuinely is the fix for those, so that advice is correct here.
        from bson import ObjectId

        await _test_db_connection["mmm_models"].update_one(
            {"_id": ObjectId(trained_run["id"])},
            {"$set": {"model_file_path": None}, "$unset": {"model_save_error": ""}},
        )
        resp = await client.get(f"/runs/{trained_run['id']}/download", headers=auth_headers)
        assert resp.status_code == 404
        detail = resp.json()["detail"]
        assert "Retrain it" in detail
        # It must not assert a cause it cannot know. Two situations produce this
        # state and they are indistinguishable after the fact; every Meridian run
        # was the *second* one (a silently-failed save), not the first.
        assert "before model export" not in detail

    async def test_a_path_pointing_at_a_missing_file_is_not_a_500(
        self, client, auth_headers, trained_run, _test_db_connection,
    ):
        from bson import ObjectId

        await _test_db_connection["mmm_models"].update_one(
            {"_id": ObjectId(trained_run["id"])},
            {"$set": {"model_file_path": "/nonexistent/gone.joblib"}},
        )
        resp = await client.get(f"/runs/{trained_run['id']}/download", headers=auth_headers)
        assert resp.status_code == 404
        assert "removed from disk" in resp.json()["detail"]

    async def test_another_user_cannot_download_your_model(
        self, client, other_auth_headers, trained_run,
    ):
        resp = await client.get(
            f"/runs/{trained_run['id']}/download", headers=other_auth_headers,
        )
        assert resp.status_code == 404


class TestDeleteAndOwnership:
    async def test_delete_run(self, client, auth_headers, trained_run):
        resp = await client.delete(f"/runs/{trained_run['id']}", headers=auth_headers)
        assert resp.status_code == 204
        resp = await client.get(f"/runs/{trained_run['id']}", headers=auth_headers)
        assert resp.status_code == 404

    async def test_other_user_cannot_read_run(self, client, other_auth_headers, trained_run):
        resp = await client.get(f"/runs/{trained_run['id']}", headers=other_auth_headers)
        assert resp.status_code == 404

    async def test_other_user_cannot_delete_run(self, client, auth_headers, other_auth_headers, trained_run):
        resp = await client.delete(f"/runs/{trained_run['id']}", headers=other_auth_headers)
        assert resp.status_code == 404
        resp = await client.get(f"/runs/{trained_run['id']}", headers=auth_headers)
        assert resp.status_code == 200
