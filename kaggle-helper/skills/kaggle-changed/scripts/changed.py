#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""List the Kaggle discussions and notebooks whose insights.md changed since the last review.

Usage:
    uv run changed.py [--mark FILE] list
    uv run changed.py [--mark FILE] diff <dir> [<dir> ...]
    uv run changed.py [--mark FILE] mark <commit>

The mark is a commit: everything in insights.md as of that commit has been reviewed. It is the
`reviewed:` line in the front matter of FILE (default: kaggle/reviewed.md, from the repository
root). Only `mark` writes it. Use another FILE to keep a separate mark for another purpose.

list    compares insights.md under kaggle/ at the mark with the working tree, including files
        not committed yet. The first line of the output is a summary, then one line per target:
            {"from": <commit of the mark or null>, "to": <HEAD or null>, "changed": <count>,
             "uncommitted": <count>}
            {"dir": ..., "kind": "discussion"|"notebook", "state": "new"|"updated",
             "insightsBytes": ..., "uncommitted": <true when it differs from HEAD>}
        `new` had no insights.md at the mark. Without a mark, everything is `new`.
diff    prints the diff of insights.md since the mark
mark    writes the commit to FILE, with today's date. After a review, pass the `to` of the list
        that was reviewed, not the current HEAD, so that later changes are listed next time.
        Files that were uncommitted are listed again next time too.

Differences only in the `取得:`, `公開スコア:` and `監査:` lines and in the `## 監査` section are
ignored: they change when the same content is fetched again or audited.

Exit status: 1 when the commit of the mark or the given commit does not exist, or a directory
has no insights.md.
"""

import argparse
import difflib
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

DEFAULT_MARK = "kaggle/reviewed.md"
KINDS = {"discussions": "discussion", "notebooks": "notebook"}
VOLATILE_RE = re.compile(r"^(取得|公開スコア|監査):")
FRONT_MATTER_RE = re.compile(r"\A---\n(.*?)^---\n", re.M | re.S)
REVIEWED_RE = re.compile(r"^reviewed:[ \t]*(\S*).*$", re.M)
DATE_RE = re.compile(r"^date:.*$", re.M)
NEW_MARK = """---
reviewed: {commit}
date: {date}
---

`kaggle/` の資料を、どの commit の `insights.md` まで確認したかの印。`kaggle-changed` skill が読み書きする。
"""


class Failure(Exception):
    """An error to show to the user without a traceback."""


def git(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=root, input=stdin, capture_output=True, check=True
    ).stdout


def resolve_commit(root: Path, name: str) -> str | None:
    proc = subprocess.run(
        [
            "git",
            "rev-parse",
            "--verify",
            "-q",
            "--end-of-options",
            f"{name}^{{commit}}",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else None


def marked_commit(root: Path, mark: Path) -> str | None:
    """The commit of the mark, or None when nothing has been marked yet."""
    if not mark.exists():
        return None
    front = FRONT_MATTER_RE.match(mark.read_text())
    m = REVIEWED_RE.search(front.group(1)) if front else None
    if not m or not m.group(1):
        raise Failure(f"{mark}: front matter に reviewed: が無い")
    commit = resolve_commit(root, m.group(1))
    if commit is None:
        # 印を無いものとして扱うと、全件が確認の対象に戻ってしまう
        raise Failure(
            f"{mark}: reviewed: の commit {m.group(1)} がこのリポジトリに無い"
        )
    return commit


def contents_at(
    root: Path, commit: str | None, paths: list[str]
) -> dict[str, str | None]:
    """The files as of the commit. None for a file that was not there."""
    if commit is None or not paths:
        return dict.fromkeys(paths)
    request = "".join(f"{commit}:{p}\n" for p in paths).encode()
    out = git(root, "cat-file", "--batch", stdin=request)
    result: dict[str, str | None] = {}
    pos = 0
    for p in paths:
        end = out.index(b"\n", pos)
        head = out[pos:end]
        pos = end + 1
        if head.endswith(b" missing"):
            result[p] = None
            continue
        size = int(head.rsplit(b" ", 1)[1])
        result[p] = out[pos : pos + size].decode("utf-8", "replace")
        pos += size + 1  # 中身の後の改行
    return result


def body(text: str) -> list[str]:
    """The lines of insights.md without what a refetch or an audit changes."""
    lines = []
    in_audit = False
    for line in text.splitlines():
        if line.startswith("## "):
            in_audit = line.rstrip() == "## 監査"
        if not in_audit and not VOLATILE_RE.match(line):
            lines.append(line)
    # `## 監査` が最後の節だと、その前の空行だけが残る
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def insights_files(root: Path) -> list[str]:
    return sorted(
        str(p.relative_to(root))
        for kind in KINDS
        for p in (root / "kaggle" / kind).glob("*/insights.md")
        if not p.parent.name.startswith(".")
    )


def cmd_list(root: Path, mark: Path) -> None:
    since = marked_commit(root, mark)
    head = resolve_commit(root, "HEAD")
    paths = insights_files(root)
    old, committed = contents_at(root, since, paths), contents_at(root, head, paths)
    rows = []
    for p in paths:
        data = (root / p).read_bytes()
        now = data.decode("utf-8", "replace")
        before = old[p]
        if before is not None and body(before) == body(now):
            continue
        at_head = committed[p]
        rows.append(
            {
                "dir": str(Path(p).parent),
                "kind": KINDS[Path(p).parts[1]],
                "state": "new" if before is None else "updated",
                "insightsBytes": len(data),
                "uncommitted": at_head is None or body(at_head) != body(now),
            }
        )
    summary = {
        "from": since,
        "to": head,
        "changed": len(rows),
        "uncommitted": sum(r["uncommitted"] for r in rows),
    }
    for row in [summary, *rows]:
        print(json.dumps(row, ensure_ascii=False))


def cmd_diff(root: Path, mark: Path, dirs: list[str]) -> None:
    since = marked_commit(root, mark)
    paths = []
    for d in dirs:
        # 作業ディレクトリからのパスでも、リポジトリのルートからのパスでもよい
        found = next(
            (f for f in (Path(d), root / d) if (f / "insights.md").is_file()), None
        )
        if found is None or not found.resolve().is_relative_to(root):
            raise Failure(f"{d}: insights.md が無い")
        paths.append(str((found.resolve() / "insights.md").relative_to(root)))
    old = contents_at(root, since, paths)
    for p in paths:
        before = old[p]
        lines = difflib.unified_diff(
            body(before) if before is not None else [],
            body((root / p).read_text(errors="replace")),
            f"{p} ({since[:8] if since and before is not None else '無し'})",
            f"{p} (今)",
            lineterm="",
        )
        print("\n".join(lines) or f"{p}: 変わっていない")


def cmd_mark(root: Path, mark: Path, name: str) -> None:
    commit = resolve_commit(root, name)
    if commit is None:
        raise Failure(f"commit {name} がこのリポジトリに無い")
    today = date.today().isoformat()
    if mark.exists():
        text = mark.read_text()
        front = FRONT_MATTER_RE.match(text)
        if not front or not REVIEWED_RE.search(front.group(1)):
            raise Failure(f"{mark}: front matter に reviewed: が無いので、書き換えない")
        head = REVIEWED_RE.sub(f"reviewed: {commit}", front.group(1), count=1)
        head = DATE_RE.sub(f"date: {today}", head, count=1)
        mark.write_text(text[: front.start(1)] + head + text[front.end(1) :])
    else:
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(NEW_MARK.format(commit=commit, date=today))
    print(json.dumps({"mark": str(mark), "reviewed": commit}, ensure_ascii=False))


def main() -> int:
    ap = argparse.ArgumentParser(
        description="insights.md が変わった資料の一覧と、確認の印"
    )
    ap.add_argument("--mark", default=DEFAULT_MARK, metavar="FILE", help="印のファイル")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="印より後に変わった資料")
    sub.add_parser("diff", help="印からの insights.md の差分").add_argument(
        "dirs", nargs="+"
    )
    sub.add_parser("mark", help="印を commit に進める").add_argument("commit")
    args = ap.parse_args()

    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        print("git のリポジトリの中で実行する", file=sys.stderr)
        return 1
    root = Path(proc.stdout.strip()).resolve()
    mark = root / args.mark
    try:
        if args.cmd == "list":
            cmd_list(root, mark)
        elif args.cmd == "diff":
            cmd_diff(root, mark, args.dirs)
        else:
            cmd_mark(root, mark, args.commit)
    except Failure as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
