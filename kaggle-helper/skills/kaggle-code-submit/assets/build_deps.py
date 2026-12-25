"""Build an offline wheelhouse for a Kaggle code competition.

Run this as the only cell of the deps notebook (internet ON), on the same accelerator and
the same Environment (Docker image) as the submission notebook. It writes to the notebook
output, which the submission notebook attaches through kernel_sources (or a Dataset).

Only the packages that the image does not already provide are downloaded. The installed
packages of the image are used as constraints, so the resolver keeps their versions; a
requirement that needs a different version of a preinstalled package fails here, loudly,
instead of silently replacing it in the submission.

Edit REQUIREMENTS (or put a requirements.txt next to this notebook's inputs and point
REQUIREMENTS_FILE at it). ALLOW_UPGRADE lists preinstalled packages that may be replaced.

Outputs (under OUT):
    wheels/                 the wheels to install offline
    kaggle-deps-lock.txt    name==version of every wheel, the source of truth for install_deps.py
    base-freeze.txt         the image's packages when the lock was made
    report.json             pip's installation report
    base-pip-check.txt      problems pip check already reports in the image (Kaggle images have
                            some); only problems beyond these count as failures
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REQUIREMENTS = [
    # "polars==1.30.0",
    # "git+https://github.com/owner/repo@<commit>",
]
REQUIREMENTS_FILE = None  # e.g. "/kaggle/input/my-codes/requirements.txt"
ALLOW_UPGRADE: list[str] = []  # e.g. ["transformers"]

OUT = Path(os.environ.get("DEPS_OUT", "/kaggle/working"))
WHEELS = OUT / "wheels"
PIP = [sys.executable, "-m", "pip"]


def run(cmd: list[str], hint: str = "") -> str:
    print("$", " ".join(cmd), flush=True)
    res = subprocess.run(cmd, text=True, capture_output=True)
    if res.stdout.strip():
        print(res.stdout.strip())
    if res.returncode != 0:
        print(res.stderr.strip(), file=sys.stderr)
        raise SystemExit(f"command failed (exit {res.returncode}). {hint}".strip())
    return res.stdout


def pip_check() -> set[str]:
    res = subprocess.run(PIP + ["check", "--disable-pip-version-check"], text=True, capture_output=True)
    return {line.strip() for line in res.stdout.splitlines() if line.strip() and "No broken" not in line}


def canon(name: str) -> str:
    return name.lower().replace("_", "-").replace(".", "-")


def main() -> None:
    reqs = list(REQUIREMENTS)
    if REQUIREMENTS_FILE:
        reqs += [
            line.strip()
            for line in Path(REQUIREMENTS_FILE).read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
    if not reqs:
        raise SystemExit("REQUIREMENTS is empty")

    OUT.mkdir(parents=True, exist_ok=True)
    if WHEELS.exists():
        shutil.rmtree(WHEELS)
    WHEELS.mkdir()

    # 1. The image's packages, as name==version (pip list never prints "name @ url",
    #    which constraints do not accept).
    base = run(PIP + ["list", "--format=freeze", "--disable-pip-version-check"])
    (OUT / "base-freeze.txt").write_text(base)
    base_problems = pip_check()
    (OUT / "base-pip-check.txt").write_text("".join(f"{p}\n" for p in sorted(base_problems)))
    allow = {canon(n) for n in ALLOW_UPGRADE}
    constraints = [
        line
        for line in base.splitlines()
        if "==" in line and canon(line.split("==")[0]) not in allow
    ]
    cfile = OUT / "constraints.txt"
    cfile.write_text("\n".join(constraints) + "\n")

    # 2. What would be newly installed. Satisfied packages are left out of the report.
    report = OUT / "report.json"
    run(
        PIP
        + ["install", "--dry-run", "--quiet", "--disable-pip-version-check"]
        + ["--report", str(report), "-c", str(cfile)]
        + reqs,
        hint="If a requirement needs another version of a preinstalled package, either pin a "
        "version that fits the image or add that package to ALLOW_UPGRADE.",
    )
    items = json.loads(report.read_text())["install"]
    if not items:
        print("Nothing to install: the image already satisfies every requirement.")

    # 3. Fetch exactly those, without their dependencies (the report already lists them).
    pinned, direct = [], []
    for it in items:
        name, version = it["metadata"]["name"], it["metadata"]["version"]
        if it.get("is_direct"):
            direct.append((name, version, it["download_info"]["url"]))
        else:
            pinned.append(f"{name}=={version}")
    if pinned:
        run(PIP + ["download", "--no-deps", "--disable-pip-version-check", "-d", str(WHEELS)] + pinned)
    for _name, _version, url in direct:
        run(PIP + ["wheel", "--no-deps", "--disable-pip-version-check", "-w", str(WHEELS), url])

    # 4. Turn source distributions into wheels, so the offline side never builds anything.
    for sdist in [p for p in WHEELS.iterdir() if p.suffix != ".whl"]:
        run(PIP + ["wheel", "--no-deps", "--disable-pip-version-check", "-w", str(WHEELS), str(sdist)])
        sdist.unlink()

    lock = sorted(f"{n}=={v}" for n, v in [(it["metadata"]["name"], it["metadata"]["version"]) for it in items])
    (OUT / "kaggle-deps-lock.txt").write_text("\n".join(lock) + "\n")

    # 5. Rehearse the offline install here, then check the environment is consistent.
    wheels = sorted(str(p) for p in WHEELS.glob("*.whl"))
    if wheels:
        run(PIP + ["install", "--no-index", "--no-deps", "--disable-pip-version-check"] + wheels)
    new_problems = pip_check() - base_problems
    cfile.unlink()
    if new_problems:
        raise SystemExit("pip check found new problems:\n" + "\n".join(sorted(new_problems)))
    print(f"\n{len(lock)} packages locked:")
    print("\n".join(lock))


main()
