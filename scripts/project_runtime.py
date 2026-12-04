"""Recovery-only lifecycle commands. Never import the agent or submit incidents."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "postmortem-copilot-recovery-20261115"
SERVICES = ("cart-svc", "checkout-svc", "frontend-svc", "prometheus", "grafana", "alertmanager")
ROLES = {"backend": 8001, "automation": 8002, "frontend": 5173}
PYTHON = Path("/usr/bin/python3")
NODE_BIN = Path.home() / ".nvm/versions/node/v24.19.0/bin"
SAFE_ENV = {"AUTOMATION_ENABLED", "AUTOMATION_DB_PATH", "INCIDENT_WEBHOOK_TOKEN_FILE",
            "LOG_DB_PATH", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING"}
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Failure(Exception):
    """Only fixed, credential-free diagnostics are exposed to the terminal."""


def command(argv, *, timeout=15, cwd=ROOT, env=None):
    try:
        result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        raise Failure(f"{Path(argv[0]).name} unavailable or timed out ({timeout}s).") from None
    if result.returncode:
        # Docker/config/import errors can contain environment values. Keep raw output private.
        raise Failure(f"{Path(argv[0]).name} command failed (exit {result.returncode}); check dependencies, Docker Desktop and permissions.")
    return result.stdout


def get(url, *, token=None, origin=False):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    if origin:
        headers["Origin"] = "http://localhost:5173"
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with HTTP.open(request, timeout=2) as response:
            return response.status, response.read(4 * 1024 * 1024), response.headers
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, b"", exc.headers
        finally:
            exc.close()
    except (OSError, urllib.error.URLError, TimeoutError):
        return 0, b"", {}


def get_json(url, **kwargs):
    code, body, _ = get(url, **kwargs)
    if code != 200:
        raise Failure(f"Read-only HTTP check failed: {url} (HTTP {code or 'unreachable'}).")
    try:
        return json.loads(body)
    except (ValueError, UnicodeError):
        raise Failure(f"Invalid JSON response from {url}.") from None


def wait_ready(check, label, seconds=45):
    deadline = time.monotonic() + seconds
    while True:
        try:
            check()
            return
        except Failure:
            if time.monotonic() >= deadline:
                raise Failure(f"{label} did not become ready within {seconds}s; components already running were left in place.") from None
            time.sleep(0.5)


class Runtime:
    def __init__(self, root=ROOT):
        self.root = Path(root).resolve()
        self.runtime = self.root / ".runtime"
        self.log_db = self.root / "demo-services/log-data/shared_logs.db"
        self.store = self.root / "backend/data/automatic_incidents.sqlite3"
        self.token_file = self.root / "backend/data/webhook-token"
        self.compose = ["docker", "compose", "-p", PROJECT,
                        "-f", str(self.root / "docker-compose.yml"),
                        "-f", str(self.root / "docker-compose.automation.yml"),
                        "--profile", "automation"]

    @contextlib.contextmanager
    def lock(self):
        if self.runtime.is_symlink():
            raise Failure("Runtime directory must not be a symlink.")
        self.runtime.mkdir(mode=0o700, exist_ok=True)
        info = self.runtime.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise Failure(".runtime must be owned by the current user with mode 0700.")
        fd = os.open(self.runtime / "lifecycle.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            if os.fstat(fd).st_uid != os.getuid() or not stat.S_ISREG(os.fstat(fd).st_mode):
                raise Failure("Unsafe lifecycle lock file.")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Failure("Another startup/shutdown is in progress; retry after it finishes.") from None
            yield
        finally:
            os.close(fd)

    def docker_available(self):
        if not shutil.which("docker"):
            raise Failure("Docker CLI is missing. Start Docker Desktop with WSL integration enabled.")
        endpoint = os.environ.get("DOCKER_HOST")
        if os.environ.get("DOCKER_CONTEXT") or not endpoint:
            endpoint = command(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], timeout=5).strip()
        if not endpoint.startswith("unix://"):
            raise Failure("Only a local Unix Docker socket is supported; remote Docker targets are refused.")
        command(["docker", "info", "--format", "{{.ID}}"], timeout=8)
        command(["docker", "compose", "version"], timeout=5)

    def containers(self):
        ids = command(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={PROJECT}"], timeout=8).split()
        if not ids:
            raise Failure("Missing recovery containers: " + ", ".join(SERVICES) + ". No replacements will be created.")
        if len(ids) > len(SERVICES):
            raise Failure("Unexpected extra recovery containers; operator inspection is required.")
        try:
            entries = json.loads(command(["docker", "inspect", *ids], timeout=8))
            result = {}
            for item in entries:
                labels = item["Config"]["Labels"]
                service = labels.get("com.docker.compose.service")
                if labels.get("com.docker.compose.project") != PROJECT or service not in SERVICES or service in result:
                    raise Failure("Unexpected or duplicate container in recovery project.")
                if Path(labels.get("com.docker.compose.project.working_dir", "")).resolve() != self.root:
                    raise Failure("Recovery container belongs to a different repository directory.")
                if item["Name"].lstrip("/") != f"{PROJECT}-{service}-1":
                    raise Failure("Unexpected recovery container identity.")
                self.validate_mounts(item, service)
                result[service] = item
            if set(result) != set(SERVICES):
                raise Failure("Missing recovery services: " + ", ".join(sorted(set(SERVICES) - result.keys())) + ". No replacements will be created.")
            return result
        except (ValueError, KeyError, TypeError):
            raise Failure("Cannot validate recovery container configuration.") from None

    def validate_mounts(self, item, service):
        mounts = item["Mounts"]
        legacy = self.root / "demo-services/shared_logs.db"
        for mount in mounts:
            source = Path(mount["Source"]).resolve()
            if source == legacy or source in legacy.parents:
                raise Failure(f"{service}: a mount could expose original database artifacts.")
            if legacy.exists() and source.is_file() and source.samefile(legacy):
                raise Failure(f"{service}: mount aliases the original database.")
        if service in SERVICES[:3]:
            log_mounts = [m for m in mounts if m["Destination"].startswith("/app/log-data")]
            expected = self.log_db.parent.resolve()
            if len(log_mounts) != 1 or Path(log_mounts[0]["Source"]).resolve() != expected or log_mounts[0]["Destination"] != "/app/log-data" or not log_mounts[0]["RW"]:
                raise Failure(f"{service}: expected the shared recovery log directory mount.")
            env = dict(x.split("=", 1) for x in item["Config"].get("Env", []) if "=" in x)
            if env.get("LOG_DB_PATH") != "/app/log-data/shared_logs.db":
                raise Failure(f"{service}: LOG_DB_PATH does not point to the recovery database.")
        if service == "alertmanager":
            tokens = [m for m in mounts if m["Destination"] == "/run/secrets/incident-webhook-token"]
            if len(tokens) != 1 or Path(tokens[0]["Source"]).resolve() != self.token_file.resolve() or tokens[0]["RW"]:
                raise Failure("Alertmanager must use the existing read-only webhook token mount.")

    @contextlib.contextmanager
    def read_db(self, path):
        legacy = self.root / "demo-services/shared_logs.db"
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 or path.resolve() == legacy.resolve():
            raise Failure(f"Missing or unsafe recovery database: {path.relative_to(self.root)}. No replacement will be created.")
        try:
            with contextlib.closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.1)) as db:
                db.execute("PRAGMA query_only=ON")
                yield db
        except (sqlite3.Error, ValueError, KeyError, TypeError):
            raise Failure(f"Recovery database is unreadable or invalid: {path.relative_to(self.root)}.") from None

    def records(self):
        with self.read_db(self.store) as db:
            return [json.loads(body) for body, in db.execute("SELECT body FROM incidents")]

    def require_automatic_idle(self):
        records = self.records()
        if any(not isinstance(r, dict) or r.get("generation_status") not in {"complete", "failed"}
               or r.get("initial_status") not in {"captured", "failed"}
               or r.get("lifecycle") != "resolved" for r in records):
            raise Failure("Automatic incident work is pending/running or unresolved. Leave services running and wait for completion; no records were changed.")

    def token(self):
        try:
            if self.token_file.is_symlink() or not self.token_file.is_file():
                raise OSError
            token = self.token_file.read_text().strip()
            if len(token) < 24 or "\n" in token or "\r" in token:
                raise OSError
            return token
        except OSError:
            raise Failure("Existing webhook token file is missing, unreadable or invalid; credentials will not be regenerated.") from None

    def prerequisites(self):
        for name in ("docker-compose.yml", "docker-compose.automation.yml", ".env", "infra/alertmanager/alertmanager.yml"):
            if not (self.root / name).is_file():
                raise Failure(f"Missing required configuration: {name}.")
        self.token()
        with self.read_db(self.log_db) as db:
            db.execute("SELECT timestamp,service,level,message,trace_id,extra FROM logs LIMIT 0")
        self.records()
        # Imports/config parsing only. No app, graph, MCP calls, database writes or provider requests.
        check = ("import fastapi,uvicorn,langgraph,langchain_groq,langchain_mcp_adapters,mcp,requests,yaml; "
                 "from dotenv import dotenv_values; from importlib.metadata import version; "
                 "v=version('mcp').split('.'); assert int(v[0])==1 and int(v[1])>=28; "
                 "c=dotenv_values('.env'); import os; "
                 "assert os.getenv('GROQ_API_KEY') or c.get('GROQ_API_KEY'); "
                 "assert os.getenv('GROQ_MODEL') or c.get('GROQ_MODEL')")
        check_env = os.environ.copy()
        for key in ("VIRTUAL_ENV", "PYTHONPATH"):
            check_env.pop(key, None)
        command([str(PYTHON), "-B", "-c", check], timeout=20, cwd=self.root, env=check_env)
        if not (NODE_BIN / "node").is_file() or not (NODE_BIN / "npm").is_file():
            raise Failure("The documented Node 24.19.0 / npm installation is missing; no packages will be installed.")
        command([str(NODE_BIN / "node"), "--version"], timeout=5)
        if not (self.root / "frontend/node_modules/vite/bin/vite.js").is_file():
            raise Failure("Frontend dependencies are missing; install them separately with operator approval.")
        command([*self.compose, "config", "--quiet"], timeout=10)

    def process(self, pid):
        """Read only identity metadata and an allowlist of non-secret environment keys."""
        try:
            base = Path("/proc") / str(pid)
            fields = (base / "stat").read_text().rsplit(")", 1)[1].split()
            if fields[0] == "Z" or base.stat().st_uid != os.getuid():
                return None
            args = (base / "cmdline").read_bytes().decode(errors="replace").rstrip("\0").split("\0")
            # Avoid reading unrelated processes' environments.
            cwd = str((base / "cwd").resolve(strict=True))
            if cwd not in {str(self.root), str(self.root / "frontend"), str(self.root / "backend")}:
                return None
            env = {}
            for part in (base / "environ").read_bytes().decode(errors="replace").split("\0"):
                key, sep, value = part.partition("=")
                if sep and key in SAFE_ENV:
                    env[key] = value
            try:
                log = os.readlink(base / "fd/1")
            except OSError:
                log = "unavailable"
            return {"pid": pid, "start_ticks": fields[19], "uid": os.getuid(),
                    "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                    "cwd": cwd, "exe": str((base / "exe").resolve(strict=True)),
                    "args": args, "env": env, "log": log}
        except (OSError, ValueError, IndexError):
            return None

    @staticmethod
    def option(args, key):
        try:
            return args[args.index(key) + 1]
        except (ValueError, IndexError):
            return None

    def is_role(self, info, role):
        if not info or info["uid"] != os.getuid():
            return False
        args, env = info["args"], info["env"]
        if role == "frontend":
            return (info["cwd"] == str(self.root / "frontend")
                    and info["exe"] == str((NODE_BIN / "node").resolve())
                    and len(args) > 1
                    and Path(args[1]).resolve() == (self.root / "frontend/node_modules/vite/bin/vite.js").resolve()
                    and self.option(args, "--port") == "5173"
                    and self.option(args, "--host") in {"localhost", "127.0.0.1"}
                    and "--strictPort" in args)
        if (info["cwd"] != str(self.root) or info["exe"] != str(PYTHON.resolve())
                or args[1:4] != ["-m", "uvicorn", "backend.app.main:app"]
                or self.option(args, "--port") != str(ROLES[role])
                or self.option(args, "--host") != ("127.0.0.1" if role == "backend" else "0.0.0.0")
                or "--reload" in args or self.option(args, "--workers") not in {None, "1"}):
            return False
        if env.get("AUTOMATION_ENABLED") != ("0" if role == "backend" else "1") or env.get("LOG_DB_PATH") != str(self.log_db):
            return False
        if env.get("LANGCHAIN_TRACING_V2") != "false" or env.get("LANGSMITH_TRACING") != "false":
            return False
        return role == "backend" or (env.get("AUTOMATION_DB_PATH") == str(self.store)
                                      and env.get("INCIDENT_WEBHOOK_TOKEN_FILE") == str(self.token_file))

    def listeners(self):
        output = command(["ss", "-H", "-ltnp", "( sport = :8001 or sport = :8002 or sport = :5173 )"], timeout=5)
        found = {role: set() for role in ROLES}
        for line in output.splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            port = parts[3].rsplit(":", 1)[-1]
            for role, number in ROLES.items():
                if port == str(number):
                    owners = {int(pid) for pid in re.findall(r"pid=(\d+)", line)}
                    found[role].update(owners or {0})
        return found

    def discover(self):
        owners = self.listeners()
        found = {}
        for role, pids in owners.items():
            if pids:
                if len(pids) != 1:
                    raise Failure(f"Port {ROLES[role]} has multiple/unknown owners; refusing to change it.")
                info = self.process(next(iter(pids)))
                if not self.is_role(info, role):
                    raise Failure(f"Port {ROLES[role]} is occupied by an unrelated or differently configured process; it will not be killed.")
                found[role] = info
        # Detect a matching backend that is still binding, or a duplicate automation worker.
        candidates = {role: [] for role in ROLES}
        for base in Path("/proc").iterdir():
            if base.name.isdigit():
                info = self.process(int(base.name))
                for role in ROLES:
                    if self.is_role(info, role):
                        candidates[role].append(info)
        for role, entries in candidates.items():
            if len(entries) > 1:
                raise Failure(f"Multiple {role} processes detected; operator inspection is required.")
            if entries and role not in found:
                found[role] = entries[0]
        return found

    def save(self, role, info):
        logs = self.log_directory()
        source = Path(info.get("log", ""))
        if source.is_absolute() and source.is_file() and source.parent != logs:
            # Expose adopted logs without moving/reopening a live process's stdout.
            link = logs / f"{role}-adopted-{info['pid']}-{info['start_ticks']}.log"
            if link.is_symlink():
                if link.resolve() != source.resolve():
                    raise Failure("An adopted log link points elsewhere; existing logs were preserved.")
            elif link.exists():
                raise Failure("An adopted log path already exists; existing logs were preserved.")
            else:
                link.symlink_to(source)
        target = self.runtime / f"{role}.pid.json"
        temporary = self.runtime / f".{role}.{uuid.uuid4().hex}.tmp"
        data = {"role": role, "root": str(self.root), "process": info}
        try:
            fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w") as file:
                json.dump(data, file)
                file.write("\n")
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def stale_records(self):
        for role in ROLES:
            path = self.runtime / f"{role}.pid.json"
            if not path.exists():
                continue
            try:
                if path.is_symlink() or path.stat().st_uid != os.getuid():
                    raise ValueError
                data = json.loads(path.read_text())
                old = data["process"]
                current = self.process(old["pid"])
                if data.get("root") != str(self.root) or not self.same_process(old, current) or not self.is_role(current, role):
                    raise ValueError
            except (OSError, ValueError, KeyError, TypeError):
                print(f"Ignoring stale/invalid {role} PID record; identity will be discovered independently.")

    @staticmethod
    def same_process(old, current):
        return current is not None and all(old.get(k) == current.get(k) for k in ("pid", "uid", "start_ticks", "boot_id"))

    def app_ready(self, role):
        port = ROLES[role]
        if role == "frontend":
            if get("http://localhost:5173/")[0] != 200:
                raise Failure("Frontend not ready.")
            code, body, _ = get("http://localhost:5173/src/api/client.js")
            if code != 200 or b"http://localhost:8001" not in body:
                raise Failure("Frontend API target does not match the main backend.")
            return
        if get_json(f"http://localhost:{port}/health") != {"status": "ok"}:
            raise Failure(f"{role} health check failed.")
        if role == "automation":
            if get(f"http://localhost:{port}/alerts/incidents")[0] != 401:
                raise Failure("Automation authentication is not enforced.")
            get_json(f"http://localhost:{port}/alerts/incidents", token=self.token())
        else:
            code, _, headers = get(f"http://localhost:{port}/incidents/startup-readiness-check", origin=True)
            if code != 404 or headers.get("Access-Control-Allow-Origin") != "http://localhost:5173":
                raise Failure("Main backend CORS/read-only API check failed.")
            if get(f"http://localhost:{port}/alerts/incidents")[0] != 503:
                raise Failure("Automation must remain disabled on the browser backend.")

    def monitoring_ready(self):
        for port, path in ((9090, "/-/ready"), (9093, "/-/ready"), (3000, "/api/health"),
                           (5000, "/metrics"), (5001, "/metrics"), (5003, "/metrics")):
            if get(f"http://localhost:{port}{path}")[0] != 200:
                raise Failure(f"Recovery service on port {port} is not ready.")
        data = get_json("http://localhost:9090/api/v1/targets").get("data", {}).get("activeTargets", [])
        if len(data) != 3 or {t["labels"].get("job") for t in data} != set(SERVICES[:3]) or any(t.get("health") != "up" for t in data):
            raise Failure("Prometheus requires all three recovery scrape targets UP.")

    def no_alerts(self):
        if get_json("http://localhost:9090/api/v1/alerts").get("data", {}).get("alerts") or get_json("http://localhost:9093/api/v2/alerts"):
            raise Failure("Active alerts present; refusing to start or stop an automatic investigation worker.")

    def log_directory(self):
        logs = self.runtime / "logs"
        if logs.is_symlink():
            raise Failure("Runtime log directory must not be a symlink.")
        logs.mkdir(mode=0o700, exist_ok=True)
        if logs.stat().st_uid != os.getuid() or stat.S_IMODE(logs.stat().st_mode) & 0o077:
            raise Failure("Runtime log directory must be owned by the current user with mode 0700.")
        return logs

    def launch(self, role):
        env = os.environ.copy()
        for key in ("VIRTUAL_ENV", "PYTHONPATH", "INCIDENT_WEBHOOK_TOKEN", "UVICORN_RELOAD", "UVICORN_WORKERS"):
            env.pop(key, None)
        env.update(AUTOMATION_ENABLED="1" if role == "automation" else "0",
                   LOG_DB_PATH=str(self.log_db), LANGCHAIN_TRACING_V2="false",
                   LANGSMITH_TRACING="false", PYTHONDONTWRITEBYTECODE="1")
        env["PATH"] = str(NODE_BIN) + os.pathsep + env.get("PATH", "/usr/bin:/bin")
        if role == "automation":
            env.update(AUTOMATION_DB_PATH=str(self.store), INCIDENT_WEBHOOK_TOKEN_FILE=str(self.token_file))
        args = [str(PYTHON), "-m", "uvicorn", "backend.app.main:app", "--host",
                "0.0.0.0" if role == "automation" else "127.0.0.1", "--port", str(ROLES[role]), "--workers", "1"]
        cwd = self.root
        if role == "frontend":
            # Direct Vite entry point avoids orphan npm/sh wrapper processes on shutdown.
            args = [str(NODE_BIN / "node"), str(self.root / "frontend/node_modules/vite/bin/vite.js"),
                    "--host", "localhost", "--port", "5173", "--strictPort"]
            cwd = self.root / "frontend"
        logs = self.log_directory()
        log = logs / f"{role}-{time.time_ns()}.log"
        fd = os.open(log, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as output:
            process = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                       stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        info = None
        for _ in range(30):
            info = self.process(process.pid)
            if self.is_role(info, role) or process.poll() is not None:
                break
            time.sleep(0.1)
        if info:
            self.save(role, info)
        if process.poll() is not None or not self.is_role(info, role):
            raise Failure(f"{role} failed during launch; inspect private log {log}.")
        wait_ready(lambda: self.app_ready(role), role)
        return info

    def start(self):
        with self.lock():
            self.docker_available()
            containers = self.containers()
            self.prerequisites()
            self.stale_records()
            found = self.discover()  # All port/ownership conflicts fail before Docker/process mutations.
            for role in found:
                self.app_ready(role)
            if "automation" not in found:
                self.require_automatic_idle()  # Never replay unfinished saved work.
            stopped = [name for name, item in containers.items() if item["State"]["Status"] != "running"]
            if any(item["State"]["Status"] not in {"running", "exited", "created"} for item in containers.values()):
                raise Failure("A recovery container is paused, restarting or in an unexpected state; operator inspection is required.")
            if stopped:
                command([*self.compose, "start", *stopped], timeout=60)
            wait_ready(self.monitoring_ready, "Recovery monitoring", seconds=60)
            current = self.containers()
            if any(current[name]["Id"] != item["Id"] or current[name]["State"]["Status"] != "running" for name, item in containers.items()):
                raise Failure("Recovery container identity/state changed during startup; inspect before continuing.")
            for role in ROLES:
                if role in found:
                    print(f"{role}: already running (PID {found[role]['pid']}); recognized without restart.")
                    self.save(role, found[role])
                else:
                    if role == "automation":
                        self.require_automatic_idle()
                        self.no_alerts()
                    found[role] = self.launch(role)
                    print(f"{role}: started (PID {found[role]['pid']}).")
            print("Recovery stack ready: six existing containers; authentication and frontend API checks passed.")
            self.urls()

    def terminate(self, role, info):
        current = self.process(info["pid"])
        if not self.same_process(info, current) or not self.is_role(current, role):
            raise Failure(f"{role} identity changed; no signal sent.")
        if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
            raise Failure("Safe shutdown requires Linux pidfd support; no signal sent.")
        try:
            descriptor = os.pidfd_open(info["pid"])
        except ProcessLookupError:
            return
        try:
            current = self.process(info["pid"])
            if not self.same_process(info, current) or not self.is_role(current, role):
                raise Failure(f"{role} PID changed before termination; no signal sent.")
            signal.pidfd_send_signal(descriptor, signal.SIGTERM)
        finally:
            os.close(descriptor)
        deadline = time.monotonic() + 20
        while self.same_process(info, self.process(info["pid"])):
            if time.monotonic() >= deadline:
                raise Failure(f"{role} did not exit after 20s; no forced kill. Shutdown incomplete; remaining services left running.")
            time.sleep(0.1)
        print(f"{role}: gracefully stopped.")

    def stop(self, *, confirm_manual_idle=False, dry_run=False):
        # Dry runs do not create lock/PID/log files or send any signal/Compose stop.
        manager = contextlib.nullcontext() if dry_run else self.lock()
        with manager:
            self.docker_available()
            containers = self.containers()
            self.stale_records()
            found = self.discover()
            self.require_automatic_idle()
            if "backend" in found and not confirm_manual_idle:
                if not dry_run and sys.stdin.isatty():
                    answer = input("The API cannot list manual investigations. Confirm none are running by typing idle: ")
                    confirm_manual_idle = answer.strip() == "idle"
                if not confirm_manual_idle:
                    raise Failure("Cannot verify manual investigation activity. When the UI has no running investigation, use ./stop.sh --confirm-manual-idle. Nothing was stopped.")
            if "automation" in found:
                self.app_ready("automation")
                self.no_alerts()
            if dry_run:
                print("DRY RUN: would stop Alertmanager, recheck automatic work, gracefully stop project host processes, then Compose stop recovery services.")
                self.urls()
                return
            # Pause incoming webhooks first; recheck for work delivered during preflight.
            if containers["alertmanager"]["State"]["Status"] == "running":
                command([*self.compose, "stop", "--timeout", "10", "alertmanager"], timeout=25)
            try:
                self.require_automatic_idle()
                for role in ("automation", "frontend", "backend"):
                    if role in found:
                        self.terminate(role, found[role])
                command([*self.compose, "stop", "--timeout", "15", *SERVICES], timeout=60)
            except (Failure, OSError):
                print("Shutdown incomplete. Alertmanager may be paused; remaining components were preserved. Use ./status.sh.")
                raise
            after = self.containers()
            if any(item["State"]["Status"] not in {"exited", "created"} for item in after.values()) or self.discover():
                raise Failure("Shutdown incomplete; some project components are still running.")
            if any(after[name]["Id"] != containers[name]["Id"] for name in SERVICES):
                raise Failure("Container identity changed during shutdown; operator inspection required.")
            print("Project stopped. Recovery containers, images, volumes, databases and evidence are preserved.")

    def urls(self):
        print("Application: http://localhost:5173/")
        print("Backend API: http://localhost:8001/docs | Authenticated automation: http://localhost:8002/docs")
        print("Prometheus: http://localhost:9090/ | Grafana: http://localhost:3000/ | Alertmanager: http://localhost:9093/")
        print(f"Runtime/PID records: {self.runtime} | New logs: {self.runtime / 'logs'}")

    def status(self):
        healthy = True
        try:
            self.docker_available()
            print("Docker daemon: available (local socket)")
            containers = self.containers()
            for name in SERVICES:
                state = containers[name]["State"]
                health = state.get("Health", {}).get("Status", "no Docker healthcheck")
                print(f"{name}: {state['Status']} ({health})")
                healthy &= state["Status"] == "running" and health != "unhealthy"
        except Failure as exc:
            print(f"Docker/recovery validation: {exc}")
            healthy = False
        self.stale_records()
        try:
            found = self.discover()
        except Failure as exc:
            print(f"Port conflict: {exc}")
            found = {}
            healthy = False
        for role, port in ROLES.items():
            try:
                if role not in found:
                    raise Failure("missing or not recognized")
                self.app_ready(role)
                print(f"{role}: ready on {port} (PID {found[role]['pid']}); log: {found[role]['log']}")
            except Failure as exc:
                print(f"{role}: {exc}")
                healthy = False
        for label, url in (("Prometheus", "http://localhost:9090/-/ready"), ("Alertmanager", "http://localhost:9093/-/ready"), ("Grafana", "http://localhost:3000/api/health")):
            ready = get(url)[0] == 200
            print(f"{label} readiness: {'ready' if ready else 'unreachable/not ready'}")
            healthy &= ready
        try:
            self.monitoring_ready()
            print("Demo metrics and Prometheus targets: all three UP")
            self.require_automatic_idle()
            print("Saved automatic incidents: idle")
        except Failure as exc:
            print(str(exc))
            healthy = False
        print("Manual investigation activity: not enumerable through the existing API; confirm idle before shutdown.")
        self.urls()
        return 0 if healthy else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "status"))
    parser.add_argument("--confirm-manual-idle", action="store_true", help="assert no manual investigations are running (stop only)")
    parser.add_argument("--dry-run", action="store_true", help="read-only shutdown plan (stop only)")
    args = parser.parse_args()
    if args.action != "stop" and (args.confirm_manual_idle or args.dry_run):
        parser.error("shutdown options are only valid with stop.sh")
    runtime = Runtime()
    try:
        if args.action == "status":
            return runtime.status()
        if args.action == "start":
            runtime.start()
        else:
            runtime.stop(confirm_manual_idle=args.confirm_manual_idle, dry_run=args.dry_run)
        return 0
    except Failure as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print("No original containers/databases were targeted. Run ./status.sh to inspect any components left running.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted; detached components were left in place. Run ./status.sh.", file=sys.stderr)
        return 130
    except (OSError, ValueError, KeyError, TypeError):
        print("ERROR: Runtime inspection failed safely; no automatic repair or forced cleanup. Run ./status.sh and inspect local prerequisites.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
