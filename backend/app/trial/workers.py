"""Persistent leases for visitor-only application processes."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import time

import httpx

from .provision import discard, guest_name, provision, refill, state_dir
from .sandbox import start_command


class TrialCapacityError(RuntimeError):
    pass


@dataclass(frozen=True)
class Lease:
    port: int
    bearer: str
    user: dict
    case_id: str
    expires_in: int


def _identity(pid):
    try:
        # Linux /proc/<pid>/stat: state and starttime; disambiguate PID reuse across boots.
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] != "Z":
            return Path("/proc/sys/kernel/random/boot_id").read_text().strip() + ":" + fields[19]
    except (FileNotFoundError, ProcessLookupError):
        pass
    return None


def _write(folder, row):
    tmp = folder / "lease.tmp"
    tmp.write_text(json.dumps(row))
    tmp.chmod(0o600)
    tmp.replace(folder / "lease.json")


def _read(folder):
    return json.loads((folder / "lease.json").read_text())


def _seed_visit(client, project):
    sample = json.loads(Path(__file__).with_name("showcase.json").read_text(encoding="utf-8"))
    picture = sample["image_id"]
    photo = (project / "data/pad_ufes20/images" / picture).read_bytes()
    if hashlib.sha256(photo).hexdigest() != sample["sha256"]:
        raise RuntimeError("PAD source image fingerprint mismatch")
    visit = sample["visit"]
    case = client.post("/v1/outpatient-cases", json=visit).raise_for_status().json()["case_id"]
    materials = f"/v1/encounters/{case}/materials"
    record = visit["visit_note"]["investigations"]
    source = f"{record}\n\n[Pacheco 等，PAD-UFES-20，版本 1]({sample['source_url']})\n"
    for name, content in (("原始标签与出处.md", source), ("图文分析病史.txt", sample["history_input"])):
        client.post(
            materials, data={"kind": "markdown"},
            files={"file": (name, content.encode("utf-8"), "text/plain")},
        ).raise_for_status()
    client.post(
        materials,
        data={"kind": "photo", "site": visit["lesion_site"], **sample["measurements"]},
        files={"file": (picture, photo, "image/png")},
    ).raise_for_status()
    return case


class WorkerPool:
    def __init__(self, root, project, service, capacity, idle, lifetime):
        self.root = root
        self.project = project
        self.service = service
        self.capacity = capacity
        self.idle = idle
        self.lifetime = min(12 * 3600, lifetime)
        self.spaces = self.root / "visitors"
        self.spaces.mkdir(parents=True, mode=0o700, exist_ok=True)

    @classmethod
    def from_env(cls):
        service = Path(__file__).resolve().parents[3]
        project = Path(os.getenv("XINFU_TRIAL_PROJECT", service)).resolve()
        return cls(state_dir(), project, service, int(os.getenv("XINFU_TRIAL_CAPACITY", "4")),
                   int(os.getenv("XINFU_TRIAL_IDLE_SECONDS", "3600")),
                   int(os.getenv("XINFU_TRIAL_LIFETIME_SECONDS", "14400")))

    @contextmanager
    def _lock(self):
        with (self.root / "pool.lock").open("a") as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield

    def _remove(self, folder, row):
        pid = row.get("pid")
        if pid and row.get("identity") and _identity(pid) == row["identity"]:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                os.waitpid(pid, 0)
            except ChildProcessError:
                pass
        elif pid:
            try:
                os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                pass
        # The visitor alone owns the generated role and DB. Retry cleanup on the next sweep if Postgres is down.
        _write(folder, {**row, "closing": True})
        discard(self.root, guest_name(folder.name))
        shutil.rmtree(folder)

    def _dead(self, row, now):
        if row.get("closing") or now >= row["created"] + self.lifetime:
            return True
        if row.get("pid") and row.get("identity") != _identity(row["pid"]):
            return True
        if "bearer" not in row:
            return now >= row["created"] + 180
        return now >= row["touch"] + self.idle

    def _prune_locked(self):
        now = time.time()
        for folder in self.spaces.iterdir():
            if not folder.is_dir():
                continue
            try:
                row = _read(folder)
            except FileNotFoundError:
                row = {"created": folder.stat().st_mtime}
            if self._dead(row, now):
                self._remove(folder, row)

    def prune(self):
        with self._lock():
            self._prune_locked()
        refill(self.root, self.capacity)

    def _lease(self, row):
        remaining = min(self.idle, row["created"] + self.lifetime - time.time())
        return Lease(row["port"], row["bearer"], row["user"], row["case_id"], max(1, int(remaining)))

    def resolve(self, key):
        guest_name(key)
        folder = self.spaces / key
        with self._lock():
            if not (folder / "lease.json").is_file():
                return None
            row = _read(folder)
            now = time.time()
            if self._dead(row, now):
                self._remove(folder, row)
                return None
            if "bearer" not in row:
                return None
            row["touch"] = now
            _write(folder, row)
            return self._lease(row)

    def release(self, key):
        guest_name(key)
        with self._lock():
            folder = self.spaces / key
            if folder.is_dir():
                self._remove(folder, _read(folder))

    def create(self, key):
        name = guest_name(key)
        folder = self.spaces / key
        if not (self.root / "seed/ready").is_file():
            raise RuntimeError("Public visitor seed is not ready")
        row = {"created": time.time()}
        with self._lock():
            self._prune_locked()
            if len(list(self.spaces.iterdir())) >= self.capacity:
                raise TrialCapacityError("All visitor workspaces are in use")
            folder.mkdir(mode=0o700)
            _write(folder, row)
        try:
            password = secrets.token_urlsafe(40)
            native_password = secrets.token_urlsafe(40)
            provision(self.root, name, password)
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            cmd, env = start_command(self.project, self.service, self.root, folder, port, name, password, native_password)
            with (folder / "worker.log").open("xb") as log:
                process = subprocess.Popen(cmd, env=env, cwd=folder, stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            row.update(pid=process.pid, identity=_identity(process.pid), port=port)
            with self._lock():
                _write(folder, row)
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=25) as client:
                deadline = time.monotonic() + 40
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError("Visitor application did not start")
                    try:
                        if client.get("/health", timeout=1).is_success:
                            break
                    except httpx.NetworkError:
                        pass
                    time.sleep(.18)
                else:
                    raise RuntimeError("Visitor application startup timed out")
                auth = client.post("/v1/auth/login", json={"username": "visitor", "password": native_password}).raise_for_status().json()
                client.headers["Authorization"] = "Bearer " + auth["access_token"]
                row.update(bearer=auth["access_token"], user=auth["user"], case_id=_seed_visit(client, self.project), touch=time.time())
            with self._lock():
                _write(folder, row)
            return self._lease(row)
        except BaseException:
            with self._lock():
                self._remove(folder, row)
            raise
