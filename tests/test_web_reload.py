"""Live reload: scheduler state survives restarts, reloads wait for running work, settings resolve."""
import threading
import time
from datetime import date, datetime

import pytest

import s1am.components.app as a
from s1am.metering import service as svc


@pytest.fixture(autouse=True)
def _idle(monkeypatch):
    """Other test modules leave test-client responses open, which a real server always closes."""
    monkeypatch.setitem(a._inflight, "n", 0)
    monkeypatch.setitem(a._usage_sync_state, "running", False)
    monkeypatch.setitem(a._churn_sync_state, "running", False)


def test_daily_sync_remembers_the_last_run_across_restarts(tmp_path, monkeypatch):
    state = tmp_path / "scheduler_state.json"
    runs = []
    t = svc.DailySync(lambda: runs.append(1), hour=0, name="usage-daily-sync", state_file=state)
    assert t.last_day is None
    t._save_last_day(date.today())
    # a new process (a reload) reads it back and does not run again today
    again = svc.DailySync(lambda: runs.append(1), hour=0, name="usage-daily-sync", state_file=state)
    assert again.last_day == date.today()
    other = svc.DailySync(lambda: runs.append(1), hour=0, name="churn-daily-sync", state_file=state)
    assert other.last_day is None                      # one key per scheduler
    state.write_text("not json")
    assert svc.DailySync(lambda: None, state_file=state).last_day is None


def test_daily_sync_saves_after_a_run(tmp_path, monkeypatch):
    state = tmp_path / "s.json"
    t = svc.DailySync(lambda: None, hour=0, check_every=0, name="x", state_file=state)
    calls = []

    def stop(_):
        calls.append(1)
        raise SystemExit
    monkeypatch.setattr(svc.time, "sleep", stop)
    with pytest.raises(SystemExit):
        t.run()
    assert svc.DailySync(lambda: None, name="x", state_file=state).last_day == datetime.now().date()


def test_inflight_counts_streams_until_closed(monkeypatch):
    client = a.app.test_client()
    assert a._inflight["n"] == 0
    resp = client.get("/", buffered=False)
    assert a._inflight["n"] == 1 and "1 request in flight" in a.busy_jobs()
    resp.close()
    assert a._inflight["n"] == 0


def test_busy_jobs_lists_running_syncs(monkeypatch):
    monkeypatch.setitem(a._usage_sync_state, "running", True)
    monkeypatch.setitem(a._churn_sync_state, "running", True)
    assert a.busy_jobs() == ["usage sync", "churn sync"]


def test_reload_waits_for_running_work(monkeypatch):
    from werkzeug import _reloader
    fired = []
    monkeypatch.setattr(_reloader.ReloaderLoop, "trigger_reload", lambda self, f: fired.append(f))
    a._install_reload_guard(poll=0.01, max_wait=5)
    monkeypatch.setitem(a._usage_sync_state, "running", True)
    th = threading.Thread(target=_reloader.ReloaderLoop.trigger_reload, args=(None, "x.py"))
    th.start()
    time.sleep(0.1)
    assert fired == []                                  # held back while the sync runs
    a._usage_sync_state["running"] = False
    th.join(2)
    assert fired == ["x.py"]


def test_reload_gives_up_waiting_after_the_cap(monkeypatch):
    from werkzeug import _reloader
    fired = []
    monkeypatch.setattr(_reloader.ReloaderLoop, "trigger_reload", lambda self, f: fired.append(f))
    a._install_reload_guard(poll=0.01, max_wait=0.05)
    monkeypatch.setitem(a._churn_sync_state, "running", True)
    _reloader.ReloaderLoop.trigger_reload(None, "y.py")
    assert fired == ["y.py"]


def test_reload_setting_and_process_roles(monkeypatch):
    monkeypatch.delenv("S1AM_WEB_RELOAD", raising=False)
    monkeypatch.setattr("s1am.api.config.Config.section", classmethod(lambda cls, name: {}))
    assert a.reload_enabled() is True
    assert a.reload_enabled(False) is False
    monkeypatch.setenv("S1AM_WEB_RELOAD", "off")
    assert a.reload_enabled() is False
    monkeypatch.delenv("WERKZEUG_RUN_MAIN", raising=False)
    assert a.is_server_process(False) is True           # no reload: one process does everything
    assert a.is_server_process(True) is False           # the watcher only restarts the server
    monkeypatch.setenv("WERKZEUG_RUN_MAIN", "true")
    assert a.is_server_process(True) is True


def test_templates_reload_without_restart():
    assert a.app.config["TEMPLATES_AUTO_RELOAD"] is True and a.app.jinja_env.auto_reload is True
