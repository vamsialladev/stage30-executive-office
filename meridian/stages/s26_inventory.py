"""The open-source inventory of the new loyalty service: `python -m meridian.stages.s26_inventory` (needs Docker).

The list is read from the program that was built, and each license from the library's own Maven file. Writing it again
sets every row to "not scanned yet": run `python -m meridian.stages.s26_scan` after it.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import subprocess  # noqa: S404
import tarfile
import xml.etree.ElementTree as ET  # noqa: S405
import zipfile
from pathlib import Path
from typing import Any

from meridian.stages.s26_docker import CACHE, IMAGES, LOYALTY, LabError, build

INVENTORY = LOYALTY / "libraries.csv"
FIELDS = ("library", "version", "group", "direct", "license", "license_from", "bytes", "sha256", "known_flaws")
NOT_SCANNED = "not scanned yet"
CARRIED = ("spring-boot-jarmode-tools", "org.springframework.boot", "spring-boot-loader-tools")


def shipped(jar: Path) -> dict[str, dict[str, Any]]:
    """Every library inside the program, by file name."""
    out = {}
    with zipfile.ZipFile(jar) as z:
        for name in z.namelist():
            if re.fullmatch(r"BOOT-INF/lib/[^/]+\.jar", name):
                body = z.read(name)
                out[Path(name).name] = {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    return out


def listed() -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(INVENTORY.read_text(encoding="utf-8"))))


def file_name(row: dict[str, str]) -> str:
    return f"{row['library']}-{row['version']}.jar"


def _poms() -> dict[tuple[str, str, str], ET.Element]:
    """All Maven files in the build's library cache."""
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{CACHE['21']}:/m2:ro", IMAGES["run-21"], "sh", "-c",  # noqa: S603, S607
                        "cd /m2/repository && find . -name '*.pom' -print0 | tar -cf - --null -T -"],
                       capture_output=True, timeout=300)
    if r.returncode:
        raise LabError(f"the library cache cannot be read: {r.stderr.decode()[-300:]}")
    out = {}
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as t:
        for m in t.getmembers():
            *group, artifact, version, _ = Path(m.name).as_posix().removeprefix("./").split("/")
            raw = re.sub(rb'\sxmlns="[^"]+"', b"", t.extractfile(m).read(), count=1)
            out[".".join(group), artifact, version] = ET.fromstring(raw)  # noqa: S314  Maven's own files, no entities
    return out


def _license(poms: dict[tuple[str, str, str], ET.Element], key: tuple[str, str, str]) -> tuple[str, str]:
    """From the library's own file, or from the parent that it names."""
    first = key
    while key in poms:
        names = [x.text.strip() for x in poms[key].findall("licenses/license/name") if x.text]
        if names:
            return " / ".join(names), "own Maven file" if key == first else f"parent {key[1]}"
        parent = poms[key].find("parent")
        if parent is None:
            break
        key = tuple((parent.findtext(k) or "").strip() for k in ("groupId", "artifactId", "version"))
    return "", ""


def write() -> int:
    jar, poms = build("modern"), _poms()
    direct = {d.findtext("artifactId") for d in ET.fromstring(re.sub(  # noqa: S314
        rb'\sxmlns="[^"]+"', b"", (LOYALTY / "modern" / "pom.xml").read_bytes(), count=1)).findall(
        "dependencies/dependency")}
    by_file = {f"{a}-{v}.jar": (g, a, v) for g, a, v in poms}
    rows = []
    for name, found in sorted(shipped(jar).items()):
        key = by_file.get(name)
        if not key and name.startswith(CARRIED[0]):  # Spring Boot's build tool puts it in, so Maven never sees it
            version = name.removeprefix(CARRIED[0] + "-").removesuffix(".jar")
            key = (CARRIED[1], CARRIED[0], version)
            text, _ = _license(poms, (CARRIED[1], CARRIED[2], version))
            where = f"{CARRIED[2]}, which contains it"
        elif key:
            text, where = _license(poms, key)
        else:
            raise LabError(f"no Maven file for {name}")
        rows.append({"library": key[1], "version": key[2], "group": key[0],
                     "direct": "yes" if key[1] in direct else "no", "license": text,
                     "license_from": where, **found, "known_flaws": NOT_SCANNED})
    if missing := [r["library"] for r in rows if not r["license"]]:
        raise LabError(f"no license found for {', '.join(missing)}")
    with INVENTORY.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return len(rows)


if __name__ == "__main__":
    print(f"{write()} libraries written to {INVENTORY}")
