
# The page sends X-S1AM on every state-changing request; the Flask test client does the same.
from flask.testing import FlaskClient as _FC
from s1am.components import app as _appmod


class _S1amClient(_FC):
    def open(self, *a, **kw):
        h = dict(kw.pop("headers", None) or {})
        h.setdefault("X-S1AM", "1")
        return super().open(*a, headers=h, **kw)


_appmod.app.test_client_class = _S1amClient


# Feature flags: tests see every page and never read or write the real ~/.config/s1am/features.json.
import pytest as _pytest


@_pytest.fixture(autouse=True)
def _all_features(monkeypatch, tmp_path):
    monkeypatch.setenv("S1AM_FEATURES", "all")
    monkeypatch.setenv("S1AM_FEATURES_FILE", str(tmp_path / "features.json"))
    # Tests never read or change the repo's shared console list.
    monkeypatch.setenv("S1AM_SHARED_CONSOLES", str(tmp_path / "shared_consoles.json"))
