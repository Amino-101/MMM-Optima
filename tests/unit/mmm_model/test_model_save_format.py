"""Which file a trained model is saved as, and what happens when it cannot be.

This exists because of a bug the integration suite could not see. Every
integration test runs under `force_bayesian_backend`, which pins the fast
MAP+Laplace runner — so `TestDownload` exercised the `.joblib` path and passed,
while the **Meridian** path, the one that actually runs in this repo, raised
ImportError on every save for months:

    from meridian.schema.serde.meridian_serde import save_meridian
    ImportError: Schema dependencies not found.
    Please install meridian with `pip install google-meridian[schema]`

`save_meridian` lives behind meridian's optional `[schema]` extra and the import
is inside the function, so it only fails at call time. The caller catches it,
logs a warning and leaves the run TRAINED with no file — which surfaced to the
user as a Download button that spun and did nothing.

These tests are unit-level and stub the meridian modules, so they cover the
format decision on any machine regardless of which extras are installed.
"""

from __future__ import annotations

import sys
import types

import pytest

from app.services.mmm_model.meridian_runner import MeridianRunner

pytestmark = pytest.mark.unit


SERDE_MODULE = "meridian.schema.serde.meridian_serde"


class TestPreferredExtension:
    def test_binpb_when_the_schema_extra_imports(self, monkeypatch):
        stub = types.ModuleType(SERDE_MODULE)
        stub.save_meridian = lambda mmm, path: None
        monkeypatch.setitem(sys.modules, SERDE_MODULE, stub)
        assert MeridianRunner.preferred_extension() == ".binpb"

    def test_pkl_when_it_does_not(self, monkeypatch):
        # The real failure mode: `google-meridian` installed, `[schema]` not.
        def explode(name, *args, **kwargs):
            if name == SERDE_MODULE:
                raise ImportError(
                    "Schema dependencies not found. Please install meridian "
                    "with `pip install google-meridian[schema]`."
                )
            return original(name, *args, **kwargs)

        import builtins
        original = builtins.__import__
        monkeypatch.delitem(sys.modules, SERDE_MODULE, raising=False)
        monkeypatch.setattr(builtins, "__import__", explode)
        assert MeridianRunner.preferred_extension() == ".pkl"

    def test_it_is_probed_not_assumed(self):
        # Whatever this machine has, it must be one of the two we can write.
        assert MeridianRunner.preferred_extension() in MeridianRunner.SAVE_FORMATS


class TestServiceUsesTheRunnersFormat:
    def test_the_extension_comes_from_the_runner_not_a_literal(self, monkeypatch):
        """The service used to hardcode `.binpb` for every Meridian run.

        That is the bug in one line: it named a format the install could not
        write, and the mismatch only showed up as a silently-swallowed warning.
        """
        import app.services.mmm_model.meridian_service as svc_mod

        saved: dict = {}

        class FakeRunner(MeridianRunner):
            def __init__(self):        # bypass the real constructor
                pass

            def save(self, path: str) -> None:
                saved["path"] = path

        monkeypatch.setattr(svc_mod, "_MERIDIAN_AVAILABLE", True)
        monkeypatch.setattr(svc_mod, "MeridianRunner", FakeRunner)
        monkeypatch.setattr(MeridianRunner, "preferred_extension", staticmethod(lambda: ".pkl"))

        service = svc_mod.MeridianService()
        service._runner = FakeRunner()

        returned = service.save_model("/tmp/run123")
        assert returned.endswith(".pkl"), returned
        assert saved["path"] == returned, "the path written must be the path returned"

    def test_the_bayesian_fallback_still_writes_joblib(self, monkeypatch):
        import app.services.mmm_model.meridian_service as svc_mod

        saved: dict = {}

        class FakeBayes:
            def save(self, path: str) -> None:
                saved["path"] = path

        monkeypatch.setattr(svc_mod, "_MERIDIAN_AVAILABLE", False)
        service = svc_mod.MeridianService()
        service._runner = FakeBayes()

        returned = service.save_model("/tmp/run123")
        assert returned.endswith(".joblib")
        assert saved["path"] == returned


class TestSaveRoutesToTheRightWriter:
    """`save()` must call the writer that matches the extension it was handed."""

    def _runner(self) -> MeridianRunner:
        runner = MeridianRunner.__new__(MeridianRunner)
        runner._fitted = True          # type: ignore[attr-defined]
        runner._mmm = object()         # type: ignore[attr-defined]
        return runner

    def test_binpb_goes_through_save_meridian(self, monkeypatch, tmp_path):
        calls: list = []
        stub = types.ModuleType(SERDE_MODULE)
        stub.save_meridian = lambda mmm, path: calls.append(("serde", path))
        monkeypatch.setitem(sys.modules, SERDE_MODULE, stub)

        target = tmp_path / "run.binpb"
        self._runner().save(str(target))
        assert calls == [("serde", str(target))]

    def test_pkl_goes_through_save_mmm(self, monkeypatch, tmp_path):
        calls: list = []
        model_mod = sys.modules.get("meridian.model.model")
        assert model_mod is not None, "meridian.model.model should be importable"
        monkeypatch.setattr(
            model_mod, "save_mmm", lambda mmm, path: calls.append(("pickle", path)),
        )

        target = tmp_path / "run.pkl"
        self._runner().save(str(target))
        assert calls == [("pickle", str(target))]

    def test_an_unfitted_runner_refuses_to_save(self):
        runner = MeridianRunner.__new__(MeridianRunner)
        runner._fitted = False         # type: ignore[attr-defined]
        with pytest.raises(RuntimeError, match="not been fitted"):
            runner.save("/tmp/whatever.pkl")
