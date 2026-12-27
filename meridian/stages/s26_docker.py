"""Builds and starts the two loyalty services in containers. Nothing is installed on the computer itself.

Everything started here has this stage's label and a name of its own for each run. Only that is ever removed. Ports are
open on 127.0.0.1 only, and the database password is made for one run and never saved.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import secrets
import shutil
import subprocess  # noqa: S404
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.stages.s26_gate import FILES

LOYALTY = paths.ROOT / "loyalty"
CONTRACT = LOYALTY / "contract"
WORK = paths.ROOT / "var" / "loyalty"
LABEL = "meridian.stage=26"
MIN_FREE = 15_000_000_000
IMAGES = {
    "build-8": "maven:3-eclipse-temurin-8@sha256:828a9894009a9f6b62389a1b9b830f5202ec0ec3c5e188da0b0ab2562567afb8",
    "build-21": "maven:3.9-eclipse-temurin-21@sha256:99e61abcff91a9b1333463bd8451fb18495d6eba9250ac66a338b518f8278320",
    "run-8": "eclipse-temurin:8-jre@sha256:cba57bb506447fab0e462a01b9ef71b511a0c5cd182c5b05834702daa23cebff",
    "run-21": "eclipse-temurin:21-jre@sha256:29a28010cbba870b62ada5c495c258393aef8476c9ba886059de4901024bbd6b",
    "postgres": "postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325"}
# name: (source folder, Java, patch that turns today's source into this one)
JARS: dict[str, tuple[str, str, str | None]] = {
    "legacy": ("legacy", "8", None), "modern": ("modern", "21", None),
    "modern-release-1": ("modern", "21", "release-1.patch"),
    "modern-generated-change": ("modern", "21", "generated-change.patch")}
CACHE = {"8": "s26-maven-8", "21": "s26-maven-21"}


class LabError(RuntimeError):
    pass


def docker(*args: str, ok: bool = True, env: dict[str, str] | None = None, timeout: int = 900) -> Any:
    """Values that nobody should see go in `env`, never in the arguments."""
    try:
        r = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8",  # noqa: S603, S607
                           env={**os.environ, **(env or {})}, timeout=timeout)
    except FileNotFoundError as exc:
        raise LabError("Docker is not installed") from exc
    if ok and r.returncode:
        raise LabError(f"docker {args[0]} failed: {r.stderr.strip()[-600:]}")
    return r


def available() -> bool:
    try:
        return docker("version", "--format", "{{.Server.Version}}", ok=False, timeout=30).returncode == 0
    except (LabError, subprocess.TimeoutExpired):
        return False


def check_space() -> float:
    free = shutil.disk_usage(paths.ROOT).free
    if free < MIN_FREE and not os.environ.get("CI"):
        raise LabError(f"only {free / 1e9:.1f} GB free. This stage keeps at least {MIN_FREE / 1e9:.0f} GB free")
    return free / 1e9


def tree(folder: Path) -> list[Path]:
    """The source files of a folder. What a build or Python leaves behind is not source.

    Sorted as text: Windows sorts paths without regard to case, and one source must have one checksum everywhere."""
    return sorted((p for p in folder.rglob("*") if p.is_file()
                   and not {"target", "__pycache__"} & set(p.relative_to(folder).parts)),
                  key=lambda p: p.relative_to(folder).as_posix())


def fingerprint(*folders: Path) -> str:
    """One checksum over names and content, so a saved run can be tied to the source it was made from."""
    h = hashlib.sha256()
    for folder in folders:
        for p in tree(folder):
            h.update(f"{folder.name}/{p.relative_to(folder).as_posix()}\0".encode())
            h.update(hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).digest())
    return h.hexdigest()


def source_of(name: str) -> str:
    folder, java, patch = JARS[name]
    h = hashlib.sha256(f"{IMAGES[f'build-{java}']}\0{fingerprint(LOYALTY / folder)}".encode())
    if patch:
        h.update((CONTRACT / "patches" / patch).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def as_me() -> list[str]:
    """On Linux a container would leave files that belong to root. Desktop systems already map the owner."""
    return ["--user", f"{os.getuid()}:{os.getgid()}"] if sys.platform == "linux" else []


def build(name: str, tests: bool = False) -> Path:
    """The jar for this exact source. It is built once and then reused until the source changes."""
    folder, java, patch = JARS[name]
    out = WORK / "jars" / f"{name}-{source_of(name)[:16]}.jar"
    if out.exists() and not tests:
        return out
    check_space()
    src = WORK / "src" / f"{name}-{secrets.token_hex(3)}"
    for p in tree(LOYALTY / folder):
        to = src / p.relative_to(LOYALTY / folder)
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(p.read_bytes())
    try:
        if patch:  # GIT_CEILING_DIRECTORIES: treat the copy as a plain folder, not as part of this repository
            r = subprocess.run(["git", "apply", "--whitespace=nowarn",  # noqa: S603, S607
                                str(CONTRACT / "patches" / patch)], cwd=src, capture_output=True, text=True,
                               env={**os.environ, "GIT_CEILING_DIRECTORIES": str(src.parent)})
            if r.returncode:
                raise LabError(f"{patch} does not fit the source: {r.stderr[-300:]}")
        db, env, args = None, {}, []
        if tests and folder == "modern":
            db = Lab(tag="test")
            db.__enter__()
            env = {"TEST_DB_PASSWORD": db.password}
            args = ["--network", db.net, "-e", f"TEST_DB_URL=jdbc:postgresql://{db.pg}:5432/postgres",
                    "-e", "TEST_DB_USER=postgres", "-e", "TEST_DB_PASSWORD"]
        try:
            goal = ["verify"] if tests else ["-DskipTests", "package"]
            r = docker("run", "--rm", "--label", LABEL, "--memory", "2g", *args, "-v", f"{CACHE[java]}:/root/.m2",
                       "-v", f"{src}:/src", "-w", "/src", IMAGES[f"build-{java}"], "mvn", "-B", "-ntp", "-q",
                       *goal, ok=False, env=env)
        finally:
            if db:
                db.__exit__(None, None, None)
        (WORK / "logs").mkdir(parents=True, exist_ok=True)
        (WORK / "logs" / f"build-{name}.log").write_text(r.stdout + r.stderr, encoding="utf-8")
        if tests:
            results = WORK / "surefire" / name
            shutil.rmtree(results, ignore_errors=True)
            if (src / "target" / "surefire-reports").exists():
                shutil.copytree(src / "target" / "surefire-reports", results)
        if r.returncode:
            raise LabError(f"the build of {name} failed: {(r.stdout + r.stderr)[-1500:]}")
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / "target" / f"{folder}.jar", out)
        return out
    finally:
        shutil.rmtree(src, ignore_errors=True)


def build_all(names: tuple[str, ...] = tuple(JARS)) -> dict[str, Path]:
    """The first of each Java version fills its library cache. After that the rest can build side by side."""
    with ThreadPoolExecutor(2) as pool:
        first = dict(zip(names[:2], pool.map(build, names[:2]), strict=True))
        return {**first, **dict(zip(names[2:], pool.map(build, names[2:]), strict=True))}


def call(port: int, method: str, path: str, body: str | None = None, key: str | None = None,
         kind: str = "text/csv", timeout: float = 120) -> tuple[int, str]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request(method, path, body.encode() if body is not None else None,
                  {"Content-Type": kind, **({"Idempotency-Key": key} if key else {})})
        r = c.getresponse()
        return r.status, r.read().decode("utf-8")
    finally:
        c.close()


class Lab:
    """One network and one PostgreSQL for a run. Leaving it removes everything it started."""

    def __init__(self, jars: dict[str, Path] | None = None, tag: str = "run"):
        self.jars, self.id = jars or {}, f"s26-{tag}-{secrets.token_hex(3)}"
        self.net, self.pg, self.password = f"{self.id}-net", f"{self.id}-postgres", secrets.token_urlsafe(24)
        self.folder = WORK / "runs" / self.id
        self.started: list[str] = []

    def __enter__(self) -> Lab:
        check_space()
        self.folder.mkdir(parents=True)
        try:
            docker("network", "create", "--label", LABEL, self.net)
            docker("run", "-d", "--name", self.pg, "--label", LABEL, "--network", self.net, "--memory", "1g",
                   "--tmpfs", "/var/lib/postgresql/data", "-e", "POSTGRES_PASSWORD", IMAGES["postgres"],
                   "-c", "max_connections=200", env={"POSTGRES_PASSWORD": self.password})
            for _ in range(120):  # over TCP: the image first starts a private server that only answers on a socket
                if docker("exec", self.pg, "pg_isready", "-h", "127.0.0.1", "-U", "postgres", ok=False).returncode == 0:
                    return self
                time.sleep(0.5)
            raise LabError("PostgreSQL did not start")
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_: object) -> None:
        for name in [*self.started, self.pg]:
            docker("rm", "-f", "-v", name, ok=False)
        docker("network", "rm", self.net, ok=False)
        shutil.rmtree(self.folder, ignore_errors=True)

    def database(self, name: str) -> str:
        docker("exec", self.pg, "createdb", "-U", "postgres", name)
        return name

    def sql(self, db: str, query: str) -> str:
        return docker("exec", self.pg, "psql", "-U", "postgres", "-d", db, "-tAc", query).stdout.strip()

    def old(self, name: str, state: str | None = None) -> Old:
        return Old(self, name, state)


class Old:
    """The old service: one command for each batch, and a state file that it keeps in between."""

    def __init__(self, lab: Lab, name: str, state: str | None = None, jar: Path | None = None):
        self.lab, self.jar, self.folder, self.n = lab, jar or lab.jars["legacy"], lab.folder / name, 0
        self.folder.mkdir(parents=True)
        self.state_file = self.folder / "state.csv"
        if state is not None:
            self.state_file.write_text(state, encoding="utf-8", newline="")

    @property
    def state(self) -> str | None:
        return self.state_file.read_bytes().decode("utf-8") if self.state_file.exists() else None

    def _run(self, *args: str, image: str = "run-8") -> tuple[int, str]:
        r = docker("run", "--rm", "--label", LABEL, "--network", "none", *as_me(), "-v", f"{self.folder}:/work",
                   "-v", f"{self.jar.parent}:/jars:ro", "-v", f"{CONTRACT / 'MOCK_member_directory'}:/directory:ro",
                   IMAGES[image], "java", "-jar", f"/jars/{self.jar.name}", *args, ok=False)
        return r.returncode, r.stderr.strip()

    def _files(self, out: str) -> dict[str, str]:
        folder = self.folder / out
        return {p.name: p.read_bytes().decode("utf-8") for p in sorted(folder.iterdir())} if folder.is_dir() else {}

    def batch(self, text: str, directory: str = "/directory", image: str = "run-8") -> tuple[int, str, dict[str, str]]:
        self.n += 1
        (self.folder / f"in{self.n}.csv").write_text(text, encoding="utf-8", newline="")
        code, said = self._run("batch", f"/work/in{self.n}.csv", directory, "/work/state.csv", f"/work/out{self.n}",
                               image=image)
        return code, said, self._files(f"out{self.n}")

    def post(self, text: str) -> dict[str, str]:
        code, said, files = self.batch(text)
        if code:
            raise LabError(f"the old service stopped with {code}: {said[-300:]}")
        return files

    def expire(self, date: str) -> dict[str, str]:
        self.n += 1
        code, said = self._run("expire", date, "/work/state.csv", f"/work/out{self.n}")
        if code:
            raise LabError(f"the old service stopped with {code}: {said[-300:]}")
        return self._files(f"out{self.n}")


class New:
    """The new service in one container, on one database. Several can use the same database, one after the other."""

    def __init__(self, lab: Lab, db: str, drill: str = "", jar: str = "modern", *,
                 directory: str = "/contract/MOCK_member_directory", broker: Path | None = None,
                 migrations: Path | None = None, wait: bool = True):
        self.lab, self.db, self.name, self.port = lab, db, f"{lab.id}-{secrets.token_hex(3)}", 0
        where = ["-e", "SPRING_FLYWAY_LOCATIONS=classpath:db/migration,filesystem:/extra"] if migrations else []
        lab.started.append(self.name)
        docker("create", "--name", self.name, "--label", LABEL, "--network", lab.net, "--memory", "768m",
               "-p", "127.0.0.1::8080", "-e", f"DB_URL=jdbc:postgresql://{lab.pg}:5432/{db}", "-e", "DB_USER=postgres",
               "-e", "DB_PASSWORD", "-e", f"LOYALTY_DIRECTORY={directory}", "-e", "LOYALTY_BROKER=/broker",
               "-e", f"LOYALTY_DRILL={drill}", *where, IMAGES["run-21"], "java", "-XX:TieredStopAtLevel=1",
               "-XX:+UseSerialGC", "-jar", "/service.jar", env={"DB_PASSWORD": lab.password})
        # Copied in, not mounted: reading a program through a shared Windows folder was much slower in the prototype.
        docker("cp", str(lab.jars[jar]), f"{self.name}:/service.jar")
        docker("cp", str(CONTRACT), f"{self.name}:/contract")
        empty = lab.folder / f"broker-{self.name[-6:]}"
        empty.mkdir()
        docker("cp", str(broker or empty), f"{self.name}:/broker")
        if migrations:
            docker("cp", str(migrations), f"{self.name}:/extra")
        docker("start", self.name)
        if wait:
            self.wait()

    def running(self) -> bool:
        return docker("inspect", "-f", "{{.State.Running}}", self.name, ok=False).stdout.strip() == "true"

    def wait(self) -> dict[str, Any]:
        for _ in range(720):  # three minutes: this computer may be busy with other work
            if not self.port:
                found = docker("port", self.name, "8080", ok=False).stdout.split()
                self.port = int(found[0].rsplit(":", 1)[1]) if found else 0
            try:
                status, body = call(self.port, "GET", "/v1/health", timeout=5)
                if status == 200:
                    return json.loads(body)
            except (OSError, http.client.HTTPException, ValueError):
                pass
            if not self.running():
                break
            time.sleep(0.25)
        raise LabError(f"the new service did not start: {self.logs()[-1500:]}")

    def ended(self, seconds: float = 180) -> int:
        """Wait until the process has stopped by itself, and return its exit code."""
        end = time.monotonic() + seconds
        while self.running():
            if time.monotonic() > end:
                raise LabError("the new service is still running")
            time.sleep(0.25)
        return int(docker("inspect", "-f", "{{.State.ExitCode}}", self.name).stdout)

    def logs(self) -> str:
        r = docker("logs", self.name, ok=False)
        return r.stdout + r.stderr

    def stop(self) -> None:
        docker("rm", "-f", "-v", self.name, ok=False)
        self.lab.started.remove(self.name)

    def __enter__(self) -> New:
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()

    def broker(self) -> Path:
        """A copy of the MOCK broker's folder, also after the process has died."""
        out = self.lab.folder / f"copy-{secrets.token_hex(3)}"
        docker("cp", f"{self.name}:/broker", str(out))
        return out

    def call(self, method: str, path: str, body: str | None = None, key: str | None = None, **more: Any) \
            -> tuple[int, str]:
        return call(self.port, method, path, body, key, **more)

    def get(self, path: str) -> str:
        status, body = self.call("GET", path)
        if status != 200:
            raise LabError(f"GET {path} answered {status}: {body[:300]}")
        return body

    def health(self) -> dict[str, Any]:
        return json.loads(self.get("/v1/health"))

    def files(self, key: str) -> dict[str, str]:
        return {f: self.get(f"/v1/batches/{key}/files/{f}") for f in FILES}

    def post(self, text: str, key: str, path: str = "/v1/batches", kind: str = "text/csv") -> dict[str, str]:
        status, body = self.call("POST", path, text, key, kind=kind)
        if status != 201:
            raise LabError(f"POST {path} answered {status}: {body[:300]}")
        return self.files(key)

    def expire(self, date: str) -> dict[str, str]:
        status, body = self.call("POST", f"/v1/expiry-runs/{date}")
        if status != 201:
            raise LabError(f"the expiry run answered {status}: {body[:300]}")
        return {"expiry.csv": self.get(f"/v1/expiry-runs/{date[:7]}"), "balances_after_expiry.csv":
                self.get("/v1/balances")}


def clean() -> list[str]:
    """Remove what a killed run of this stage left behind: containers and networks with its label, and its folder."""
    gone = docker("ps", "-aq", "--filter", f"label={LABEL}").stdout.split()
    if gone:
        docker("rm", "-f", "-v", *gone)
    nets = docker("network", "ls", "-q", "--filter", f"label={LABEL}").stdout.split()
    for n in nets:
        docker("network", "rm", n, ok=False)
    shutil.rmtree(WORK / "runs", ignore_errors=True)
    return [*gone, *nets]
