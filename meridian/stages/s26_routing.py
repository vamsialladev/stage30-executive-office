"""One writer per member while two services run. This file decides which service gets a record, and moves the state.

It knows no points rule. A record goes to the service that writes for its member, with one exception: an ID, or the
target of a reversal, that a service already has goes to that service. Only that one can see that an ID was used
before, or that a reversal names another member. So the split answers are the same as those of one service.
"""

from __future__ import annotations

import json
from typing import Any

from meridian.stages.s26_gate import FILES, RESULTS, record_lines, rows

HEADER = "txn_id,type,member_id,amount,currency,points,event_time,reverses_txn_id"
OLD, NEW = "old", "new"


class BadState(ValueError):
    pass


def read_state(text: str) -> list[str]:
    lines = text.split("\n")
    if len(lines) < 3 or lines[0] != "circle-state,1" or lines[-1] != "" or lines[-2] != f"END,{len(lines) - 2}":
        raise BadState("this is not a complete state file")
    return lines[1:-2]


def write_state(body: list[str]) -> str:
    """The same content always gives the same bytes, so two states can be compared."""
    order = {"T": 0, "R": 1, "E": 2}

    def key(line: str) -> tuple[int, tuple[bytes, ...]]:
        kind, *f = line.split(",")
        return order[kind], tuple(x.encode() for x in f[:2 if kind == "E" else 1])
    body = sorted(set(body), key=key)
    keys = [key(x) for x in body]
    if len(set(keys)) != len(keys):
        raise BadState("the two states disagree about one ID, month or entry")
    return "\n".join(["circle-state,1", *body, f"END,{len(body) + 1}", ""])


def used_ids(state: str) -> set[str]:
    return {x.split(",")[1] for x in read_state(state) if x.startswith("T,")}


def balances(state: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for line in read_state(state):
        f = line.split(",")
        if f[0] == "T" and f[9] == "posted":
            out[f[3]] = out.get(f[3], 0) + int(f[10])
        elif f[0] == "E":
            out[f[2]] = out.get(f[2], 0) + int(f[3])
    return dict(sorted(out.items()))


def take_out(state: str, members: set[str]) -> tuple[str, str]:
    """Split a state in two: what stays, and what moves with these members. Expiry runs belong to both."""
    stay, move = [], []
    for line in read_state(state):
        f = line.split(",")
        if f[0] == "R":
            stay.append(line)
            move.append(line)
        else:
            (move if f[3 if f[0] == "T" else 2] in members else stay).append(line)
    return write_state(stay), write_state(move)


def put_back(state: str, moved: str) -> str:
    return write_state(read_state(state) + read_state(moved))


def split(batch: str, members: set[str], old_ids: set[str], new_ids: set[str]) -> dict[str, tuple[str, list[int]]]:
    """The part of a batch for each service, in file order, with the line numbers of the whole file."""
    lines = record_lines(batch)
    records = [x.split(",") for x in lines]
    good = [r if len(r) == 8 and r[0] else None for r in records]
    first: dict[str, int] = {}
    for i, r in enumerate(good):
        if r:
            first.setdefault(r[0], i)
    known = {**dict.fromkeys(old_ids, OLD), **dict.fromkeys(new_ids, NEW)}

    def owner(i: int) -> str:
        """Follow a reversal to its target. A record and its target always end at the same place, also in a circle."""
        path: list[int] = []
        while (r := good[i]) is not None:
            i = first[r[0]]
            if r[0] in known:
                return known[r[0]]
            if i in path:
                i = min(path[path.index(i):])  # a circle: everybody in it uses its first record
                break
            path.append(i)
            target = good[i][7] if good[i][1] == "REVERSE" else ""
            if target in known:
                return known[target]
            if target not in first:
                break
            i = first[target]
        return NEW if good[i] is not None and good[i][2] in members else OLD
    where = [owner(i) for i in range(len(lines))]
    out = {}
    for service in (OLD, NEW):
        mine = [i for i, w in enumerate(where) if w == service]
        out[service] = ("\n".join([HEADER, *(lines[i] for i in mine), ""]), [i + 1 for i in mine])
    return out


def join(parts: list[tuple[dict[str, str], list[int]]]) -> dict[str, str]:
    """Put the answers of both services back together, with the line numbers of the whole file."""
    out: dict[str, str] = {}
    for name in RESULTS:
        found = []
        for files, numbers in parts:
            head, *body = files[name].removesuffix("\n").split("\n")
            for line in body:
                n, _, rest = line.partition(",")
                found.append((numbers[int(n) - 1], rest))
        out[name] = "\n".join([head, *(f"{n},{rest}" for n, rest in sorted(found)), ""])
    held: dict[str, str] = {}
    for files, _ in parts:
        for r in rows(files["balances.csv"]):
            if r["member_id"] in held:
                raise BadState(f"two services hold a balance for {r['member_id']}")
            held[r["member_id"]] = r["points"]
    out["balances.csv"] = "\n".join(["member_id,points", *(f"{m},{held[m]}" for m in sorted(held)), ""])
    sums: dict[str, Any] = {}
    for files, _ in parts:
        for k, v in json.loads(files["summary.json"]).items():
            sums[k] = sums.get(k, 0) + v
    out["summary.json"] = json.dumps(sums, separators=(",", ":")) + "\n"
    return {f: out[f] for f in FILES}
