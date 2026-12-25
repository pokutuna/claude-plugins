"""Install the offline wheelhouse made by build_deps.py, in the submission notebook.

Put this in the first cell of the submission notebook (internet OFF), before any import of
the packages it installs. It fails loudly: a missing wheel, a version that differs from the
lock, or a new `pip check` problem raises, so the save-mode run shows ERROR instead of a
notebook that quietly falls back to something worse.

The deps output is found by its kaggle-deps-lock.txt, searched a few levels under
/kaggle/input. Competition data mounts are skipped, so the search stays fast. Set DEPS_DIR
to skip the search.
"""

import os
import subprocess
import sys
from importlib import metadata
from pathlib import Path

LOCK_NAME = "kaggle-deps-lock.txt"
INPUT = Path("/kaggle/input")
PIP = [sys.executable, "-m", "pip"]


def canon(name: str) -> str:
    return name.lower().replace("_", "-").replace(".", "-")


def find_deps_dir() -> Path:
    if os.environ.get("DEPS_DIR"):
        return Path(os.environ["DEPS_DIR"])
    hits = []
    frontier = [INPUT]
    for _depth in range(4):
        nxt = []
        for d in frontier:
            for child in sorted(d.iterdir()) if d.is_dir() else []:
                if child.name == "competitions" and d == INPUT:
                    continue
                if child.name == LOCK_NAME:
                    hits.append(d)
                elif child.is_dir() and not child.is_symlink():
                    nxt.append(child)
        frontier = nxt
    if len(hits) != 1:
        raise RuntimeError(f"expected one {LOCK_NAME} under {INPUT}, found {[str(h) for h in hits]}")
    return hits[0]


def pip_check() -> set[str]:
    res = subprocess.run(PIP + ["check", "--disable-pip-version-check"], text=True, capture_output=True)
    return {line.strip() for line in res.stdout.splitlines() if line.strip() and "No broken" not in line}


def install_deps() -> None:
    deps = find_deps_dir()
    lock = [line.strip() for line in (deps / LOCK_NAME).read_text().splitlines() if line.strip()]
    wheels = sorted(str(p) for p in (deps / "wheels").glob("*.whl"))
    if len(wheels) != len(lock):
        raise RuntimeError(f"{len(lock)} packages locked but {len(wheels)} wheels in {deps / 'wheels'}")

    base_check = deps / "base-pip-check.txt"
    known = set(base_check.read_text().splitlines()) if base_check.exists() else pip_check()
    if wheels:
        subprocess.run(
            PIP + ["install", "--no-index", "--no-deps", "--disable-pip-version-check", "--quiet"] + wheels,
            check=True,
        )

    wrong = []
    for line in lock:
        name, want = line.split("==", 1)
        try:
            got = metadata.version(name)
        except metadata.PackageNotFoundError:
            got = None
        if got is None or canon(got) != canon(want):
            wrong.append(f"{name}: locked {want}, installed {got}")
        print(f"{name}=={got}")
    if wrong:
        raise RuntimeError("installed versions differ from the lock:\n" + "\n".join(wrong))
    new_problems = pip_check() - known
    if new_problems:
        raise RuntimeError("pip check found new problems:\n" + "\n".join(sorted(new_problems)))
    print(f"installed {len(lock)} packages from {deps}")


install_deps()
