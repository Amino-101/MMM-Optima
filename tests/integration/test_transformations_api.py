"""Derived channels: the catalog, the preview, and enrichment.

The behaviour being pinned here is mostly about what a derived channel is *not*.
It is an analytical artefact, not new spend — so it must not join a model run
unasked, must not inflate the dataset's own totals, and must not be creatable
from another artefact. Each of those was true of the previous implementation
and each has a test.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


async def _source_channel(client, auth_headers, dataset) -> dict:
    resp = await client.get(f"/datasets/{dataset['id']}/channels", headers=auth_headers)
    return next(c for c in resp.json() if not c["is_derived"])


async def _enrich(client, auth_headers, dataset, **overrides) -> "object":
    source = overrides.pop("source", None) or await _source_channel(
        client, auth_headers, dataset
    )
    spec = {
        "source_channel_id": source["id"],
        "derived_name": f"{source['name']}_derived",
        "transformation": "adstock",
        "metric_type": "spend",
        "params": {"alpha": 0.5},
    }
    spec.update(overrides)
    return await client.post(
        f"/datasets/{dataset['id']}/enrich",
        json={"enrichments": [spec]},
        headers=auth_headers,
    )


class TestCatalog:
    async def test_every_transform_ships_its_own_controls_and_advice(
        self, client, auth_headers,
    ):
        resp = await client.get("/transformations", headers=auth_headers)
        assert resp.status_code == 200, resp.text
        catalog = resp.json()
        assert len(catalog) >= 11

        by_id = {t["id"]: t for t in catalog}
        # The UI renders from this, so each entry must be self-describing.
        for t in catalog:
            assert t["label"] and t["family"] and t["description"]
            assert t["model_fit"] in {
                "control_ready", "duplicates_model", "collinear_with_source",
            }
            assert len(t["model_fit_reason"]) > 30

        alpha = next(p for p in by_id["adstock"]["params"] if p["name"] == "alpha")
        assert (alpha["minimum"], alpha["maximum"]) == (0.0, 0.95)
        assert by_id["log"]["params"] == []

    async def test_transforms_the_model_already_fits_point_somewhere_else(
        self, client, auth_headers,
    ):
        catalog = (await client.get("/transformations", headers=auth_headers)).json()
        for t in catalog:
            if t["model_fit"] == "duplicates_model":
                assert t["use_instead"].startswith("channel_priors")


class TestPreview:
    async def test_it_returns_both_series_and_creates_nothing(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        before = (await client.get(f"/datasets/{dataset['id']}", headers=auth_headers)).json()

        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={
                "source_channel_id": source["id"], "transformation": "adstock",
                "params": {"alpha": 0.6},
            },
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body["dates"]) == len(body["source_values"]) == len(body["transformed_values"])
        assert body["model_fit"] == "duplicates_model"
        assert body["use_instead"].startswith("channel_priors")

        after = (await client.get(f"/datasets/{dataset['id']}", headers=auth_headers)).json()
        assert after["n_channels"] == before["n_channels"]

    async def test_adstock_preserves_the_level(self, client, auth_headers, dataset):
        # The previous implementation's level ratio tended to 1/(1-alpha) --
        # 4.62x at alpha=0.9 on this dataset, 8.50x on a longer flat series --
        # so a derived channel claimed several times its own spend.
        #
        # On a flat series the level is now preserved exactly (see the unit
        # test); on real data a trailing weighted average drifts a little,
        # because the early periods average a shorter window. A couple of
        # percent is the honest tolerance -- the guarantee being pinned is
        # "same order as its source", not "bit-identical".
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={
                "source_channel_id": source["id"], "transformation": "adstock",
                "params": {"alpha": 0.9},
            },
            headers=auth_headers,
        )
        assert resp.json()["total_ratio"] == pytest.approx(1.0, abs=0.03)

    async def test_the_correlation_with_the_source_is_measured_not_assumed(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)

        async def corr(transformation: str, params: dict | None = None) -> float:
            resp = await client.post(
                f"/datasets/{dataset['id']}/transform/preview",
                json={
                    "source_channel_id": source["id"], "transformation": transformation,
                    "params": params or {},
                },
                headers=auth_headers,
            )
            assert resp.status_code == 200, resp.text
            return resp.json()["correlation_with_source"]

        # An affine map cannot change Pearson correlation — a theorem, and the
        # justification for classifying these as collinear_with_source.
        assert abs(await corr("normalize")) == pytest.approx(1.0)
        assert abs(await corr("zscore")) == pytest.approx(1.0)
        # Differencing carries genuinely new information.
        assert abs(await corr("diff", {"periods": 1})) < 0.9

    async def test_a_near_copy_is_called_out(self, client, auth_headers, dataset):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={"source_channel_id": source["id"], "transformation": "normalize"},
            headers=auth_headers,
        )
        assert any("correlated" in n for n in resp.json()["notes"])

    async def test_out_of_range_parameters_are_refused_with_the_bound(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={
                "source_channel_id": source["id"], "transformation": "adstock",
                "params": {"alpha": 1.5},
            },
            headers=auth_headers,
        )
        assert resp.status_code == 422
        assert "0.95" in resp.text

    async def test_a_non_numeric_parameter_is_a_422_not_a_500(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={
                "source_channel_id": source["id"], "transformation": "adstock",
                "params": {"alpha": "abc"},
            },
            headers=auth_headers,
        )
        assert resp.status_code == 422

    async def test_a_mistyped_parameter_name_is_refused_not_ignored(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={
                "source_channel_id": source["id"], "transformation": "adstock",
                "params": {"alfa": 0.5},
            },
            headers=auth_headers,
        )
        assert resp.status_code == 422
        assert "alfa" in resp.text


class TestEnrichCreatesAnArtefactNotAChannel:
    async def test_a_derived_channel_starts_inactive(self, client, auth_headers, dataset):
        # Opt-in by design: it must not join a model run or a total unasked.
        resp = await _enrich(client, auth_headers, dataset)
        assert resp.status_code == 200, resp.text

        channels = (await client.get(
            f"/datasets/{dataset['id']}/channels", headers=auth_headers
        )).json()
        derived = next(c for c in channels if c["is_derived"])
        assert derived["is_active"] is False

    async def test_it_does_not_inflate_the_dataset_channel_count(
        self, client, auth_headers, dataset,
    ):
        before = (await client.get(f"/datasets/{dataset['id']}", headers=auth_headers)).json()
        await _enrich(client, auth_headers, dataset)
        after = (await client.get(f"/datasets/{dataset['id']}", headers=auth_headers)).json()

        # n_channels counts real channels; the artefact is counted separately.
        assert after["n_channels"] == before["n_channels"]
        # Separately, and *visibly*: the count was being written to Mongo but was
        # missing from the response schema, so the API answered None. Only a live
        # run caught it, because this test used to assert n_channels alone.
        assert after["n_derived_channels"] == 1
        assert before["n_derived_channels"] == 0

    async def test_deleting_a_derived_channel_restores_both_counts(
        self, client, auth_headers, dataset,
    ):
        # `delete_channel` recounted without the derived filter, which put the
        # derived channels straight back into n_channels the moment one was
        # deleted -- re-contaminating the count enrichment had just kept clean.
        before = (await client.get(f"/datasets/{dataset['id']}", headers=auth_headers)).json()
        await _enrich(client, auth_headers, dataset)
        await _enrich(client, auth_headers, dataset, derived_name="Second")

        channels = (await client.get(
            f"/datasets/{dataset['id']}/channels", headers=auth_headers
        )).json()
        derived = [c for c in channels if c["is_derived"]]
        assert len(derived) == 2

        resp = await client.delete(
            f"/channels/{derived[0]['id']}", headers=auth_headers,
        )
        assert resp.status_code in (200, 204), resp.text

        after = (await client.get(f"/datasets/{dataset['id']}", headers=auth_headers)).json()
        assert after["n_channels"] == before["n_channels"]
        assert after["n_derived_channels"] == 1

    async def test_a_derived_channel_cannot_be_derived_from(
        self, client, auth_headers, dataset,
    ):
        # adstock of adstock is not adstock at any alpha.
        await _enrich(client, auth_headers, dataset)
        channels = (await client.get(
            f"/datasets/{dataset['id']}/channels", headers=auth_headers
        )).json()
        derived = next(c for c in channels if c["is_derived"])

        resp = await _enrich(
            client, auth_headers, dataset, source=derived, derived_name="chained",
        )
        assert resp.status_code == 422
        assert "chaining" in resp.text.lower()

    async def test_the_transformation_is_recorded_on_the_channel(
        self, client, auth_headers, dataset,
    ):
        await _enrich(
            client, auth_headers, dataset,
            transformation="lag", params={"periods": 3}, derived_name="Lagged",
        )
        channels = (await client.get(
            f"/datasets/{dataset['id']}/channels", headers=auth_headers
        )).json()
        derived = next(c for c in channels if c["name"] == "Lagged")
        assert derived["source_channel_id"]
        entry = derived["transformations"][0]
        assert entry["type"] == "lag"
        assert entry["params"] == {"periods": 3}
        # Versioned: the maths changed, so old stored values are not comparable.
        assert entry["version"] >= 2


class TestChains:
    """Several transforms applied in order, producing one derived channel.

    The lineage field was always a list; until chains existed it only ever held
    one entry. What matters here is that the chain is applied in order, judged by
    its least safe link, and recorded whole.
    """

    async def test_a_chain_previews_and_reports_each_step(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={
                "source_channel_id": source["id"],
                "steps": [
                    {"transformation": "lag", "params": {"periods": 2}},
                    {"transformation": "moving_avg", "params": {"window": 4}},
                ],
            },
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["steps_applied"] == ["lag(periods=2)", "moving_avg(window=4)"]
        assert len(body["transformed_values"]) == len(body["dates"])

    async def test_order_matters_and_the_response_says_so(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)

        async def run(steps):
            r = await client.post(
                f"/datasets/{dataset['id']}/transform/preview",
                json={"source_channel_id": source["id"], "steps": steps},
                headers=auth_headers,
            )
            assert r.status_code == 200, r.text
            return r.json()

        lag_then_ma = await run([
            {"transformation": "lag", "params": {"periods": 3}},
            {"transformation": "moving_avg", "params": {"window": 4}},
        ])
        ma_then_lag = await run([
            {"transformation": "moving_avg", "params": {"window": 4}},
            {"transformation": "lag", "params": {"periods": 3}},
        ])
        # Not a general theorem — these two happen to commute on a flat series —
        # but on real data they differ, which is why the note is worth showing.
        assert lag_then_ma["transformed_values"] != ma_then_lag["transformed_values"]
        assert any("order" in n for n in lag_then_ma["notes"])

    async def test_a_chain_is_judged_by_its_least_safe_step(
        self, client, auth_headers, dataset,
    ):
        # `lag` alone is control_ready. Put an adstock anywhere in the chain and
        # the whole thing duplicates a curve both runners already fit.
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={
                "source_channel_id": source["id"],
                "steps": [
                    {"transformation": "lag", "params": {"periods": 1}},
                    {"transformation": "adstock", "params": {"alpha": 0.5}},
                ],
            },
            headers=auth_headers,
        )
        body = resp.json()
        assert body["model_fit"] == "duplicates_model"
        assert "adstock" in body["model_fit_reason"]
        assert body["use_instead"].startswith("channel_priors")

    async def test_enrich_stores_the_whole_chain_as_lineage(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/enrich",
            json={"enrichments": [{
                "source_channel_id": source["id"],
                "derived_name": "Chained",
                "metric_type": "spend",
                "steps": [
                    {"transformation": "lag", "params": {"periods": 2}},
                    {"transformation": "moving_avg", "params": {"window": 3}},
                ],
            }]},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text

        channels = (await client.get(
            f"/datasets/{dataset['id']}/channels", headers=auth_headers
        )).json()
        derived = next(c for c in channels if c["name"] == "Chained")
        assert [t["type"] for t in derived["transformations"]] == ["lag", "moving_avg"]
        assert derived["transformations"][0]["params"] == {"periods": 2}
        assert derived["transformations"][1]["params"] == {"window": 3}

    async def test_the_single_form_still_works_unchanged(
        self, client, auth_headers, dataset,
    ):
        # Every existing client, Bruno request and stored config sends this
        # shape; it is exactly a chain of length one.
        resp = await _enrich(client, auth_headers, dataset, derived_name="SingleForm")
        assert resp.status_code == 200, resp.text
        channels = (await client.get(
            f"/datasets/{dataset['id']}/channels", headers=auth_headers
        )).json()
        derived = next(c for c in channels if c["name"] == "SingleForm")
        assert len(derived["transformations"]) == 1

    async def test_both_forms_at_once_is_refused(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={
                "source_channel_id": source["id"],
                "transformation": "log",
                "steps": [{"transformation": "lag", "params": {"periods": 1}}],
            },
            headers=auth_headers,
        )
        assert resp.status_code == 422
        assert "not both" in resp.text

    async def test_an_over_long_chain_is_refused_with_the_limit(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={
                "source_channel_id": source["id"],
                "steps": [{"transformation": "log"}] * 6,
            },
            headers=auth_headers,
        )
        assert resp.status_code == 422
        assert "5" in resp.text

    async def test_a_bad_step_names_the_parameter_not_just_the_chain(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={
                "source_channel_id": source["id"],
                "steps": [
                    {"transformation": "lag", "params": {"periods": 1}},
                    {"transformation": "adstock", "params": {"alpha": 1.5}},
                ],
            },
            headers=auth_headers,
        )
        assert resp.status_code == 422
        assert "0.95" in resp.text


class TestItStaysOutOfTheDatasetsOwnFigures:
    async def test_it_does_not_appear_in_the_export(
        self, client, auth_headers, dataset,
    ):
        """The export is re-importable, so a derived column coming back in would
        be created as a *media* channel — the one outcome the whole design is
        built to prevent. It would also make the file disagree with the
        dataset's own `total_spend`, which excludes derived channels."""
        await _enrich(
            client, auth_headers, dataset,
            transformation="lag", params={"periods": 1}, derived_name="ExportProbe",
        )
        resp = await client.get(
            f"/datasets/{dataset['id']}/export", params={"fmt": "csv"}, headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        assert "ExportProbe" not in resp.text

    async def test_it_does_not_appear_in_the_correlation_matrix(
        self, client, auth_headers, dataset,
    ):
        """It correlates ~1.0 with the channel it was copied from — a number
        that is arithmetic, not insight, and reads as a multicollinearity
        finding to anyone scanning the matrix."""
        await _enrich(
            client, auth_headers, dataset,
            transformation="lag", params={"periods": 1}, derived_name="CorrProbe",
        )
        resp = await client.get(f"/datasets/{dataset['id']}/stats", headers=auth_headers)
        assert resp.status_code == 200, resp.text
        assert "CorrProbe" not in resp.text


class TestEnrichIsAtomic:
    async def test_a_failing_spec_writes_none_of_the_batch(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        before = (await client.get(
            f"/datasets/{dataset['id']}/channels", headers=auth_headers
        )).json()

        resp = await client.post(
            f"/datasets/{dataset['id']}/enrich",
            json={"enrichments": [
                {"source_channel_id": source["id"], "derived_name": "First",
                 "transformation": "log", "params": {}},
                {"source_channel_id": "0" * 24, "derived_name": "Second",
                 "transformation": "log", "params": {}},
            ]},
            headers=auth_headers,
        )
        assert resp.status_code == 404

        after = (await client.get(
            f"/datasets/{dataset['id']}/channels", headers=auth_headers
        )).json()
        # "First" was valid and came before the failure; it must not exist.
        assert len(after) == len(before)
        assert not any(c["name"] == "First" for c in after)

    async def test_two_specs_with_the_same_name_are_refused_up_front(
        self, client, auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/enrich",
            json={"enrichments": [
                {"source_channel_id": source["id"], "derived_name": "Same",
                 "transformation": "log"},
                {"source_channel_id": source["id"], "derived_name": "same",
                 "transformation": "lag", "params": {"periods": 1}},
            ]},
            headers=auth_headers,
        )
        assert resp.status_code == 422


class TestOwnership:
    async def test_another_user_cannot_preview_your_data(
        self, client, auth_headers, other_auth_headers, dataset,
    ):
        source = await _source_channel(client, auth_headers, dataset)
        resp = await client.post(
            f"/datasets/{dataset['id']}/transform/preview",
            json={"source_channel_id": source["id"], "transformation": "log"},
            headers=other_auth_headers,
        )
        assert resp.status_code == 404
