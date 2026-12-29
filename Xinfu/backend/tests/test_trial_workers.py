import hashlib
import time

from backend.app.trial import workers


def test_activity_and_expiration_are_separate_for_each_visitor(tmp_path, monkeypatch):
    pool = workers.WorkerPool(tmp_path, tmp_path, tmp_path, capacity=2, idle=60, lifetime=180)
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    discarded = []
    monkeypatch.setattr(workers, "discard", lambda root, db: discarded.append(db))
    keys = [hashlib.sha256(label.encode()).hexdigest() for label in ("first", "second")]
    for key in keys:
        folder = pool.spaces / key
        folder.mkdir()
        workers._write(folder, {"created": now, "touch": now, "port": 8750, "user": {"username": "visitor"},
                                "case_id": "case_" + key, "bearer": "session_" + key})

    now += 45
    assert pool.resolve(keys[0]).case_id == "case_" + keys[0]
    now += 20
    assert pool.resolve(keys[1]) is None
    assert pool.resolve(keys[0]).bearer == "session_" + keys[0]
    assert discarded == [workers.guest_name(keys[1])]
    pool.release(keys[0])
    pool.release(keys[0])
    assert discarded == [workers.guest_name(keys[1]), workers.guest_name(keys[0])]
    assert not list(pool.spaces.iterdir())


def test_absolute_lifetime_caps_recently_active_workspace(tmp_path):
    pool = workers.WorkerPool(tmp_path, tmp_path, tmp_path, capacity=1, idle=60, lifetime=180)
    assert pool._dead({"created": 100, "touch": 279, "bearer": "s"}, 280)
    assert not pool._dead({"created": 100, "touch": 279, "bearer": "s"}, 279)
