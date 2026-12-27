"""The scan of the Java libraries for known flaws: `python -m meridian.stages.s26_scan` (needs Docker and a network).

Three free tools, each pinned, and all of them only in containers. CycloneDX writes the list of libraries, OSV-Scanner
compares it with the published flaws on this computer, and Spotless counts the files whose layout differs from a common
style. Nothing is installed, no library is changed and no source file is changed. OSV-Scanner gets no library name out:
the list of all Maven flaws comes in first, and then the comparison runs without a network.

A clean result means "no published flaw on that day". It is not a proof that a library has none.
"""

from __future__ import annotations

import csv
import hashlib
import json
import secrets
import shutil
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.stages.s26_docker import CACHE, IMAGES, LABEL, LOYALTY, WORK, LabError, check_space, docker, tree
from meridian.stages.s26_inventory import CARRIED, FIELDS, INVENTORY, listed

BOM = LOYALTY / "bom.cdx.json"
STYLE = LOYALTY / "style" / "pom.xml"
CYCLONEDX = "org.cyclonedx:cyclonedx-maven-plugin:2.9.3:makeBom"
SCANNER = "ghcr.io/google/osv-scanner:v2.8.1@sha256:d643fe87a1690564aad3675d994a2b602b03ac8284f54ee832b2222d0c0c2612"
# The scan must find flaws in these, or a clean result proves nothing: Log4Shell, and an old version of what we ship.
KNOWN_BAD = ("pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1",
             "pkg:maven/org.apache.tomcat.embed/tomcat-embed-core@11.0.0")


def report() -> Path:
    return paths.reports(26) / "library_scan.json"


def purl(row: dict[str, str]) -> str:
    return f"pkg:maven/{row['group']}/{row['library']}@{row['version']}"


def _maven(src: Path, *goal: str) -> None:
    r = docker("run", "--rm", "--label", LABEL, "--memory", "2g", "-v", f"{CACHE['21']}:/root/.m2", "-v", f"{src}:/src",
               "-w", "/src", IMAGES["build-21"], "mvn", "-B", "-ntp", "-q", *goal, ok=False)
    if r.returncode:
        raise LabError(f"mvn {goal[0]} failed: {(r.stdout + r.stderr)[-1500:]}")


def _copy(folder: Path, to: Path) -> None:
    for p in tree(folder):
        target = to / p.relative_to(folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))


def bill(work: Path) -> dict[str, Any]:
    """The standard list of what the new service ships. It must name every library of the inventory, with checksum."""
    _copy(LOYALTY / "modern", work / "bom")
    _maven(work / "bom", CYCLONEDX, "-DincludeTestScope=false", "-DoutputFormat=json", "-DoutputName=bom",
           "-DincludeBomSerialNumber=false")
    bom: dict[str, Any] = json.loads((work / "bom" / "target" / "bom.json").read_text(encoding="utf-8"))
    rows = {purl(r): r for r in listed()}
    found = {c["purl"].split("?")[0]: c for c in bom["components"]}
    for name, row in rows.items():
        if name not in found and row["library"] == CARRIED[0]:  # Spring Boot's build tool adds it. Maven never sees it
            found[name] = {"type": "library", "bom-ref": name, "group": row["group"], "name": row["library"],
                           "version": row["version"], "purl": name,
                           "hashes": [{"alg": "SHA-256", "content": row["sha256"]}],
                           "description": "Added by the scan: Spring Boot's build tool puts it into the program."}
            bom["components"].append(found[name])
    if missing := sorted(set(rows) - set(found)):
        raise LabError(f"the list does not name {', '.join(missing)}")
    for name, row in rows.items():
        sums = {h["content"] for h in found[name].get("hashes", []) if h["alg"] == "SHA-256"}
        if sums != {row["sha256"]}:
            raise LabError(f"{name}: the checksum in the list is not that of the program")
    return bom


def compare(work: Path, bom: dict[str, Any]) -> dict[str, Any]:
    """The flaws of the libraries, and of two that are known to be bad."""
    folder = work / "osv"
    (folder / "db").mkdir(parents=True)
    parts = [(p, *p.removeprefix("pkg:maven/").replace("@", "/").split("/")) for p in KNOWN_BAD]
    known = {"bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1, "components": [
        {"type": "library", "group": g, "name": n, "version": v, "purl": p} for p, g, n, v in parts]}
    out = {}
    for name, body in (("control", known), ("libraries", bom)):
        (folder / f"{name}.cdx.json").write_text(json.dumps(body), encoding="utf-8")
        # The first run fetches the whole list of Maven flaws. The second one has no network at all.
        net = ["--download-offline-databases"] if name == "control" else []
        r = docker("run", "--rm", "--label", LABEL, *([] if net else ["--network", "none"]), "-v", f"{folder}:/work",
                   "-e", "OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY=/work/db", SCANNER, "scan", "source",
                   "--offline-vulnerabilities", *net, "--no-resolve", "--all-packages", "--format", "json",
                   "-L", f"/work/{name}.cdx.json", ok=False)
        if r.returncode not in (0, 1):  # 1 means that it found flaws
            raise LabError(f"the scan of {name} failed: {r.stderr[-1500:]}")
        out[name] = json.loads(r.stdout)
    archive = next((folder / "db").rglob("*.zip"))
    out["database"] = {"file": archive.name, "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
    return out


def flaws(result: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """For each scanned library: its published flaws, each with other names, severity and the fixed versions."""
    out: dict[str, list[dict[str, Any]]] = {}
    for p in (p for r in result.get("results") or [] for p in r["packages"]):
        name = f"pkg:maven/{p['package']['name'].replace(':', '/')}@{p['package']['version']}"
        score = {i: g.get("max_severity", "") for g in p.get("groups") or [] for i in g["ids"]}
        out[name] = [{"id": v["id"], "aliases": sorted(v.get("aliases") or []), "summary": v.get("summary", ""),
                      "severity": (v.get("database_specific") or {}).get("severity", "not stated"),
                      "score": score.get(v["id"], ""),
                      "fixed_in": sorted({e["fixed"] for a in v.get("affected", []) for r in a.get("ranges", [])
                                          for e in r["events"] if "fixed" in e
                                          and a["package"]["name"] == p["package"]["name"]})}
                     for v in sorted(p.get("vulnerabilities") or [], key=lambda v: v["id"])]
    return out


def layout(work: Path) -> dict[str, int]:
    """How many Java files a common style would lay out differently. Counted on a copy: the services do not change."""
    src = work / "style"
    for name in ("legacy", "modern"):
        _copy(LOYALTY / name / "src", src / name / "src")
    shutil.copyfile(STYLE, src / "pom.xml")
    before = {p: p.read_bytes() for p in src.rglob("*.java")}
    _maven(src, "spotless:apply")
    return {"java_files": len(before), "laid_out_differently": sum(p.read_bytes() != b for p, b in before.items())}


def run(day: str) -> dict[str, Any]:
    check_space()
    work = WORK / f"scan-{secrets.token_hex(3)}"
    work.mkdir(parents=True)
    try:
        bom = bill(work)
        scan = compare(work, bom)
        style = layout(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    old = flaws(scan["control"])
    control = {p: len(old.get(p, [])) for p in KNOWN_BAD}
    if not all(control.values()) or not any("CVE-2021-44228" in f["aliases"] for f in old[KNOWN_BAD[0]]):
        raise LabError("the scan did not find flaws that everybody knows, so its result means nothing")
    found, rows = flaws(scan["libraries"]), listed()
    if unseen := [purl(r) for r in rows if purl(r) not in found]:
        raise LabError(f"not scanned: {', '.join(unseen)}")
    BOM.write_text(json.dumps(bom, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    for r in rows:
        ids = [f["id"] for f in found[purl(r)]]
        r["known_flaws"] = " ".join(ids) if ids else f"none found {day}"
    with INVENTORY.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    tools = {"list": CYCLONEDX, "scan": SCANNER, "layout": "com.diffplug.spotless:spotless-maven-plugin:3.12.0"}
    out = {"date": day, "command": "python -m meridian.stages.s26_scan", "label": "measured", "tools": tools,
           "database": scan["database"], "libraries_scanned": len(rows),
           "libraries_with_known_flaws": sum(bool(found[purl(r)]) for r in rows),
           "findings": [{"library": purl(r), **f} for r in rows for f in found[purl(r)]],
           "control_flaws_found": control, "layout": style,
           "not_covered": ["the container images and the Java runtime", "libraries used only by the tests",
                           "Maven and its plugins", "flaws that nobody has published yet"]}
    report().write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return out


if __name__ == "__main__":
    from datetime import date
    result = run(date.today().isoformat())  # noqa: DTZ011  the day on this computer, as in the other documents
    print(f"{result['libraries_scanned']} libraries scanned, {result['libraries_with_known_flaws']} with known flaws")
    for f in result["findings"]:
        fixed = ", ".join(f["fixed_in"]) or "no version"
        print(f"  {f['library']}: {f['id']} {f['severity']} {f['score']} fixed in {fixed}")
    print(f"control, old versions that are known to be bad: {result['control_flaws_found']}")
    print(f"layout: {result['layout']}")
