"""A derived channel reaching a model run — end to end through the loader.

`resolve_derived_controls` is unit-tested in isolation; what these pin is the
wiring around it: that the chosen channel's *values* actually arrive, that they
arrive in `control_data` and not in the media tensor, and that the two ways a
derived channel could quietly corrupt a run are refused.

The loader is called directly rather than through a full fit: what is being
tested is which arrays get built, and a real HMC run would add minutes without
observing anything these assertions do not.
"""

from __future__ import annotations

import pytest

from app.controllers.mmm_model.mmm_controller import _load_dataset_arrays

pytestmark = pytest.mark.integration


async def _first_real_channel(client, auth_headers, dataset) -> dict:
    resp = await client.get(f"/datasets/{dataset['id']}/channels", headers=auth_headers)
    return next(c for c in resp.json() if not c["is_derived"])


async def _activate(client, auth_headers, channel_id: str) -> None:
    resp = await client.patch(
        f"/channels/{channel_id}/active", params={"is_active": True}, headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text


async def _make_derived(client, auth_headers, dataset, *, activate=True, **overrides) -> dict:
    """Create a derived channel and return its channel document.

    Activated by default because that is the normal path: a derived channel is
    created inactive, and `is_active` is the dataset-level gate on whether a
    column is available to modelling at all. `activate=False` exercises the gate.
    """
    source = await _first_real_channel(client, auth_headers, dataset)
    spec = {
        "source_channel_id": source["id"],
        "derived_name": "TV_lagged",
        "transformation": "lag",
        "metric_type": "spend",
        "params": {"periods": 2},
    }
    spec.update(overrides)
    resp = await client.post(
        f"/datasets/{dataset['id']}/enrich",
        json={"enrichments": [spec]},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text

    channels = (await client.get(
        f"/datasets/{dataset['id']}/channels", headers=auth_headers
    )).json()
    derived = next(c for c in channels if c["name"] == spec["derived_name"])
    if activate:
        await _activate(client, auth_headers, derived["id"])
        derived["is_active"] = True
    return derived


def _include(channel: dict) -> dict:
    return {"channel_priors": {channel["id"]: {"include": True}}}


class TestItArrivesAsAControl:
    async def test_an_included_derived_channel_lands_in_control_data(
        self, client, auth_headers, dataset, _test_db_connection,
    ):
        derived = await _make_derived(client, auth_headers, dataset)
        _kpi, media, controls, dates, names = await _load_dataset_arrays(
            dataset["id"], _test_db_connection, _include(derived),
        )

        assert "TV_lagged" in controls
        assert len(controls["TV_lagged"]) == len(dates)
        assert controls["TV_lagged"].sum() > 0

        # And crucially not in the media tensor: a media column needs to be
        # dollars actually spent, and `lag` discards the last k periods. In the
        # media slot the optimiser would allocate real budget against it.
        assert derived["id"] not in media
        assert "TV_lagged" not in names

    async def test_it_stays_out_unless_asked_for(
        self, client, auth_headers, dataset, _test_db_connection,
    ):
        derived = await _make_derived(client, auth_headers, dataset)
        for config in ({}, {"channel_priors": {derived["id"]: {}}}):
            _kpi, media, controls, _dates, _names = await _load_dataset_arrays(
                dataset["id"], _test_db_connection, config,
            )
            assert "TV_lagged" not in controls, config
            assert derived["id"] not in media, config

    async def test_an_inactive_derived_channel_stays_out_even_if_included(
        self, client, auth_headers, dataset, _test_db_connection,
    ):
        # The two gates mean the same thing here as for a real media channel:
        # `is_active` is the dataset-level "available to modelling", `include`
        # is the run-level "use it in this fit". Without this, the eye toggle in
        # the dataset view would visibly do nothing to a derived channel.
        derived = await _make_derived(client, auth_headers, dataset, activate=False)
        assert derived["is_active"] is False

        _kpi, _media, controls, _dates, _names = await _load_dataset_arrays(
            dataset["id"], _test_db_connection, _include(derived),
        )
        assert "TV_lagged" not in controls

        # ...and appears the moment it is activated, with the same config.
        await _activate(client, auth_headers, derived["id"])
        _kpi, _media, controls, _dates, _names = await _load_dataset_arrays(
            dataset["id"], _test_db_connection, _include(derived),
        )
        assert "TV_lagged" in controls

    async def test_the_source_channel_is_still_modelled_alongside_it(
        self, client, auth_headers, dataset, _test_db_connection,
    ):
        # A control sits beside its source rather than replacing it — which is
        # why including one needs no auto-exclusion of the other.
        source = await _first_real_channel(client, auth_headers, dataset)
        derived = await _make_derived(client, auth_headers, dataset)
        _kpi, media, controls, _dates, names = await _load_dataset_arrays(
            dataset["id"], _test_db_connection, _include(derived),
        )
        assert source["id"] in media
        assert names[source["id"]] == source["name"]
        assert "TV_lagged" in controls

    async def test_the_values_are_the_stored_derived_series(
        self, client, auth_headers, dataset, _test_db_connection,
    ):
        # Not merely present — the right numbers. A lag of 2 must reproduce the
        # source shifted by two periods.
        source = await _first_real_channel(client, auth_headers, dataset)
        derived = await _make_derived(client, auth_headers, dataset)
        _kpi, media, controls, _dates, _names = await _load_dataset_arrays(
            dataset["id"], _test_db_connection, _include(derived),
        )
        src, lagged = media[source["id"]], controls["TV_lagged"]
        assert lagged[0] == lagged[1] == 0.0
        assert lagged[2:] == pytest.approx(src[:-2], rel=1e-4)


class TestTheTwoWaysItCouldCorruptARun:
    async def test_a_name_clash_with_a_real_control_is_refused(
        self, client, auth_headers, dataset, _test_db_connection,
    ):
        # `control_data` is keyed by name, so a clash would silently drop one of
        # the two series instead of modelling both.
        csv = b"date,name,value\n2024-01-01,Overlap,1.0\n2024-01-08,Overlap,2.0\n"
        resp = await client.post(
            f"/datasets/{dataset['id']}/controls",
            files={"file": ("controls.csv", csv, "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code in (200, 201), resp.text

        derived = await _make_derived(
            client, auth_headers, dataset, derived_name="Overlap",
        )
        with pytest.raises(Exception) as exc:
            await _load_dataset_arrays(
                dataset["id"], _test_db_connection, _include(derived),
            )
        assert "Overlap" in str(exc.value)
        assert "control variable" in str(exc.value)

    async def test_a_constant_derived_channel_is_refused(
        self, client, auth_headers, dataset, _test_db_connection,
    ):
        # A control that never varies is collinear with the intercept; both
        # runners would fit it a meaningless coefficient rather than fail.
        derived = await _make_derived(client, auth_headers, dataset)
        await _test_db_connection["data_points"].update_many(
            {"channel_id": derived["id"]}, {"$set": {"value": 7.0}},
        )
        with pytest.raises(Exception) as exc:
            await _load_dataset_arrays(
                dataset["id"], _test_db_connection, _include(derived),
            )
        assert "constant" in str(exc.value).lower()
