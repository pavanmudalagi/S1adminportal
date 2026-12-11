
# The page sends X-S1AM on every state-changing request; the Flask test client does the same.
from flask.testing import FlaskClient as _FC
from s1am.components import app as _appmod


class _S1amClient(_FC):
    def open(self, *a, **kw):
        h = dict(kw.pop("headers", None) or {})
        h.setdefault("X-S1AM", "1")
        return super().open(*a, headers=h, **kw)


_appmod.app.test_client_class = _S1amClient
