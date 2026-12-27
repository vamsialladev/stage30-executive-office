"""The server's own defences, and the commands that write or delete files."""

from __future__ import annotations

import http.client
import re
import socket
import sqlite3
import threading
import time

import pytest
from helpers import copy_db

from meridian import cli, paths
from meridian.web import server, snapshot

API = "/api/v1/stage30"
READ, WRITE = f"{API}/board", f"{API}/recommendations"
WHO = {"X-Meridian-User": "u-group-board", "Content-Type": "application/json"}
WRITER = {**WHO, "X-Meridian-User": "u-group-caio"}


@pytest.fixture
def port(demo30_run, tmp_path, monkeypatch):
    monkeypatch.setenv("MERIDIAN_OUT", str(demo30_run[1]))
    s = server.make_server(copy_db(demo30_run[2], tmp_path / "web.db"))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()
    s.server_close()
    s.RequestHandlerClass.app.desk.provider.close()
    s.RequestHandlerClass.app.db.close()


def ask(port, method, path, body=None, headers=None):
    con = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    con.request(method, path, body, headers or {})
    r = con.getresponse()
    text = r.read().decode("utf-8")
    con.close()
    return r.status, text, r.headers


# The server --------------------

def test_the_front_door_leads_to_the_answer(port):
    s, _, h = ask(port, "GET", "/")
    assert s == 303 and h["Location"] == "/board" and ask(port, "GET", "/board")[0] == 200


def test_switching_persona_stays_on_this_site(port):
    for sent in ("user_id=u-group-board", "user_id=u-group-board&next=//evil.test"):
        s, _, h = ask(port, "POST", "/session", sent)
        assert s == 303 and h["Location"].startswith("/board") and "persona=u-group-board" in h["Set-Cookie"]


def test_the_pages_of_other_stages_are_not_here(port):
    for path in ("/agents", "/compare", "/customer/en", "/static/../server.py", "/board/none"):
        assert ask(port, "GET", path)[0] == 404, path
    for other in (23, 24):
        assert ask(port, "GET", f"/api/v1/stage{other}/cases", headers=WHO)[0] == 404, other


def test_unknown_identity_is_401(port):
    assert ask(port, "GET", READ)[0] == 401
    assert ask(port, "GET", READ, headers={"X-Meridian-User": "u-nobody"})[0] == 401
    assert ask(port, "GET", READ, headers=WHO)[0] == 200


def test_other_sites_cannot_reach_the_app(port):
    assert ask(port, "GET", READ, headers={**WHO, "Host": "evil.test"})[0] == 403
    assert ask(port, "POST", WRITE, "{}", {**WRITER, "Origin": "http://evil.test"})[0] == 403
    form = {**WRITER, "Content-Type": "application/x-www-form-urlencoded"}
    assert ask(port, "POST", WRITE, "x=1", form)[0] == 400
    assert ask(port, "POST", WRITE, "x" * 40_000, WRITER)[0] == 400


def test_a_refused_large_request_still_gets_its_answer(port):
    """Closing with unread data made Windows drop the answer, when the body was still on its way."""
    for host, status in ((f"127.0.0.1:{port}", b" 400 "), ("evil.test", b" 403 ")):
        with socket.create_connection(("127.0.0.1", port), timeout=20) as s:
            s.sendall(f"POST {WRITE} HTTP/1.1\r\nHost: {host}\r\nX-Meridian-User: u-group-caio\r\n"
                      "Content-Type: application/json\r\nContent-Length: 200000\r\n\r\n".encode())
            for _ in range(4):  # the answer is already waiting while the body still arrives
                time.sleep(0.1)
                s.sendall(b"x" * 50_000)
            time.sleep(0.1)
            assert status in s.recv(4096).split(b"\r\n")[0]


@pytest.mark.parametrize("raw", ["not json", "[1]", '{"a": ' * 5000, '{"no_such_field": 1}'])
def test_malformed_bodies_are_400_not_500(port, raw):
    assert ask(port, "POST", WRITE, raw, WRITER)[0] == 400


def test_pages_have_security_headers_and_hide_errors(port, monkeypatch):
    s, text, head = ask(port, "GET", "/board")
    assert s == 200 and "script-src 'self'" in head["Content-Security-Policy"] and "Python" not in head["Server"]
    assert "<script>" not in text and " style=" not in text and "onclick" not in text
    monkeypatch.setattr("meridian.web.stage30.page", lambda *_: 1 / 0)
    s, text, _ = ask(port, "GET", "/board")
    assert s == 500 and "by zero" not in text and "Traceback" not in text


# The snapshot --------------------

@pytest.mark.parametrize("bad", [
    "see private-notes.md", "key sk-abcdefghijklmnop1234", "AKIA" + "ABCDEFGHIJKLMNOP", "$5 · unverified",
    "I led a team of 20", "C:\\Users\\someone\\file", "write to a.person@company.com"])
def test_hygiene_scan_blocks_and_writes_nothing(monkeypatch, tmp_path, bad):
    monkeypatch.setenv("MERIDIAN_OUT", str(tmp_path))
    monkeypatch.setattr(snapshot, "build_30", lambda _=None: {"index.html": f"synthetic data {bad}"})
    assert snapshot.write() and not (tmp_path / "dist").exists()


# Official sources that a page may link to.
OUTSIDE: tuple[str, ...] = ("https://www.nist.gov/", "https://ai-act-service-desk.ec.europa.eu/",
                            "https://www.federalreserve.gov/")


def test_snapshot_pages_link_only_to_each_other_or_a_named_source(demo30_run, monkeypatch):
    monkeypatch.setenv("MERIDIAN_OUT", str(demo30_run[1]))
    built = snapshot.build_30(demo30_run[2])
    assert snapshot.scan(built) == []
    for name, text in built.items():
        if name.endswith(".html"):
            assert "<form" not in text and "/api/" not in text
            for href in re.findall(r'(?:href|src)="([^"#?]+)', text):
                assert href in built or href.startswith(("data:", *OUTSIDE)), f"{name} links to missing {href}"


# Saved results --------------------

REVISION = re.compile(rb'"(?:[0-9a-f]{40}|[0-9a-f]{64}|unknown)"|\bDS-[0-9a-f]{12}\b')


def test_committed_reports_match_the_code(demo30_run):
    """The saved results are what this code produces. Only revisions and checksums differ here. `tools/rebuild.sh` sets
    the revision too, and then every byte must match."""
    for kind in ("reports", "exports"):
        made = {p.name: p for p in (demo30_run[1] / kind / "stage-30").iterdir() if p.name != "manifest.json"}
        assert made
        for name, p in made.items():
            saved = paths.ROOT / kind / "stage-30" / name
            new, old = (REVISION.sub(b"#", x.read_bytes()) for x in (p, saved))
            if name == "audit.json":  # it counts all files, and this run made only a part of them
                new, old = (re.sub(rb'"files": \d+', b"", x) for x in (new, old))
            assert new == old, name


# Commands --------------------

def test_reset_command_removes_only_synthetic_files(tmp_path, monkeypatch, capsys):
    mine = tmp_path / "real.db"
    c = sqlite3.connect(mine)
    c.execute("CREATE TABLE customers (x)")
    c.commit()
    c.close()
    before = mine.read_bytes()
    monkeypatch.setenv("MERIDIAN_OUT", str(tmp_path))
    monkeypatch.setenv("MERIDIAN_DB", str(mine))
    for command in ("reset", "demo"):
        assert cli.main([command]) == 1 and mine.read_bytes() == before and "Refused" in capsys.readouterr().out
    monkeypatch.setenv("MERIDIAN_DB", str(tmp_path / "ours.db"))
    assert cli.main(["setup"]) == 0 and cli.main(["reset"]) == 0
    assert not (tmp_path / "ours.db").exists()


def test_the_commands_in_order(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MERIDIAN_OUT", str(tmp_path))
    monkeypatch.setenv("MERIDIAN_DB", str(tmp_path / "empty.db"))
    assert cli.main(["export"]) == 1 and "run `demo` first" in capsys.readouterr().out
    assert cli.main(["serve", "--port", "0"]) == 1 and "No data yet" in capsys.readouterr().out
    monkeypatch.setenv("MERIDIAN_DB", str(tmp_path / "x.db"))  # `serve` closes its file only when its process ends
    for command in ("demo", "scenarios", "export"):
        assert cli.main([command]) == 0, command
    text = capsys.readouterr().out
    assert "3 of 3 passed" in text and "Hygiene scan clean" in text and (paths.snapshot(30) / "index.html").exists()
    for _ in range(2):  # a live demo can be started again and again
        assert cli.main(["demo", "--fresh"]) == 0 and "Run `python -m meridian serve`" in capsys.readouterr().out
    assert cli.main(["reset"]) == 0 and not (tmp_path / "x.db").exists()
