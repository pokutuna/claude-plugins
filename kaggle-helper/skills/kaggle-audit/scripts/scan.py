#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Scan public code for lines that touch the outside or look obfuscated, before it is run.

Usage:
    uv run scan.py [--all] [--extract DIR] <file or dir> ...
    uv run scan.py --notebooks

Prints the matching lines by category (process, network, secret, delete, env, dynamic,
obfuscation, install, prompt). A match is a place to read, not a verdict: the criteria are in
references/criteria.md. Ordinary data files (CSV, JSON) being read or written, and environment
variables read by a plain name, are not reported.

Nothing is executed and archives are not opened. Files that were not scanned (binaries,
archives, unknown extensions) are counted at the end, so unpack or look at them separately.
Symbolic links found in a directory are not followed, because they can point outside it. They
are listed there too.

Notebooks are scanned cell by cell, without outputs. Code cells get the Python and the C/C++
patterns, because they often carry C++ source in a string or a %%writefile cell. Markdown
cells are only checked for instructions aimed at an AI.

Long base64 strings, and long quoted base85 (b85encode) strings, are decoded, decompressed
(gzip, zlib, xz, bz2) and, when the result is
text, scanned too: notebooks carry whole source files this way. Such matches are shown with
`(展開)`. A string that does not become text, is nested more than MAX_UNPACK_DEPTH deep, or of
which only a part was scanned, is reported as such and needs to be looked into.

Without --all, at most MAX_PER_CATEGORY lines per category are printed, and the number left out
is shown. --extract writes each code cell and the text of each embedded string to DIR, one file
each, to be read there (never run). Line numbers in the matches are those of these files.
Exit status: 0 when the scan ran (with or without matches), 2 on a bad argument.

--notebooks goes through every notebook under kaggle/notebooks/ of the current repository, so
that none is left without a state. The first line of audit.md in its directory has the state
and the hash of the code it is about:
    監査: <未監査|要確認|問題なし|該当なし> (コード <hash>)
When audit.md is missing or about other code, the code is scanned and audit.md is written with
the matches: 該当なし when there is none, otherwise 未監査, which is to be judged. The numbers
and the directories that are 未監査 or 要確認 are printed. kaggle-fetch does the same for each
notebook it fetches. For a notebook, only the code cells count in the hash.
"""

import argparse
import base64
import binascii
import bz2
import hashlib
import json
import lzma
import os
import re
import subprocess
import sys
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

MAX_PER_CATEGORY = 30
SHOWN_CHARS = 200
HASH_CHARS = 12
UNAUDITED, SUSPICIOUS, NO_HITS = "未監査", "要確認", "該当なし"
STATES = (UNAUDITED, SUSPICIOUS, "問題なし", NO_HITS)
AUDIT_RE = re.compile(rf"監査: ({'|'.join(STATES)}) \(コード (\w+)\)")
MIN_BLOB_CHARS = 200
MAX_UNPACKED_BYTES = 20_000_000
MAX_UNPACK_DEPTH = 3

C_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".inc", ".cu", ".cuh"}
PY_SUFFIXES = {".py", ".pyx"}
OTHER_SUFFIXES = {
    ".sh", ".bash", ".ps1", ".bat", ".cmake", ".js", ".mjs", ".ts",
    ".r", ".jl", ".rs", ".go", ".toml", ".yaml", ".yml",
}  # fmt: skip
OTHER_NAMES = {"Makefile", "CMakeLists.txt", "Dockerfile"}
# コードではないと分かっているもの。走査していないファイルとしても数えない
DATA_SUFFIXES = {
    ".csv",
    ".tsv",
    ".json",
    ".jsonl",
    ".md",
    ".txt",
    ".log",
    ".png",
    ".jpg",
    ".svg",
}

# (分類, 対象の言語, パターン)。言語は c、py、all (md を除くすべて)、text (md も含む)、cell (notebook のコードセルだけ)
PATTERNS = [
    ("process", "c", r"(?<![\w.])(system|popen|_popen|execv|execvp|execl|execlp|execve|vfork|posix_spawn|CreateProcess|ShellExecute|WinExec)\s*\(|(?<![\w.])fork\s*\(\s*\)"),
    ("process", "py", r"\b(subprocess|os\.system|os\.popen|os\.exec\w*|os\.spawn\w*|pty\.spawn)\b"),
    ("process", "cell", r"^\s*!\s*[\w./{$~]|^\s*%%?(bash|sh|script|system|sx)\b|\bget_ipython\(\)\s*\.\s*(system|getoutput|run_)"),
    ("network", "c", r"(?<![\w.])(socket|getaddrinfo|gethostbyname|curl_easy_\w+|WSAStartup|InternetOpen\w*|URLDownloadToFile\w*)\s*\("),
    ("network", "py", r"\b(urllib|requests|httpx|aiohttp|http\.client|ftplib|smtplib|paramiko|websocket|socket|kagglehub)\b|\bkaggle\s+(datasets|kernels|competitions|models)\s"),
    ("network", "all", r"\b(curl|wget|ncat|scp|rsync|Invoke-WebRequest|Start-BitsTransfer)\b|\bnc\s+-|\bssh\s+\S+@"),
    ("network", "all", r"https?://(?!www\.kaggle\.com/(code|competitions|datasets)/)"),
    ("secret", "all", r"(~/|\$HOME|expanduser|/etc/|/Users/|/home/|\.ssh\b|\.kaggle/|\.aws\b|\.netrc|kaggle\.json|id_rsa|id_ed25519|\.git-credentials|keychain|security\s+find-|kaggle_secrets|UserSecretsClient)"),
    ("secret", "all", r"\b[A-Z0-9_]*(API_KEY|API_TOKEN|ACCESS_KEY|SECRET|PASSWORD|PASSWD|_TOKEN|_CREDENTIALS?)\b|\bKAGGLE_(KEY|USERNAME)\b"),
    ("secret", "all", r"(?i)(getenv|environ\.get|environ\[|os\.getenv)\s*[(\[]?\s*[\"'][^\"']*(key|token|secret|pass|cred|auth|aws|github|gh_|openai|anthropic|hf_)"),
    ("delete", "c", r"(?<![\w.])(unlink|rmdir|chmod|chown|symlink)\s*\(|std::filesystem::(remove|remove_all|permissions)"),
    ("delete", "py", r"\b(os\.(remove|unlink|rmdir|removedirs|chmod|chown|symlink)|shutil\.(rmtree|move))\b|\.rmdir\(|\.chmod\("),
    ("delete", "all", r"\brm\s+-[rf]|\bgit\s+(reset\s+--hard|clean|push)\b"),
    ("env", "c", r"(?<![\w.])(environ|setenv|putenv)\b"),
    ("env", "py", r"os\.environ(?!\s*(\.get\s*\(|\.setdefault\s*\(|\[))|\bos\.putenv\b"),
    ("dynamic", "py", r"(?<![\w.])(eval|exec|compile|__import__)\s*\(|\b(importlib|ctypes|cffi|marshal|pickle|dill|shelve)\b"),
    ("dynamic", "c", r"\b(dlopen|LoadLibrary\w*)\s*\(|\b(asm|__asm__)\b|__attribute__\s*\(\(\s*constructor|#\s*pragma\s+comment|#\s*include\s*\"[^\"]*\.\."),
    ("obfuscation", "all", r"\b(b64decode|b85decode|a85decode|base64\.decode|codecs\.decode|zlib\.decompress|lzma\.decompress|bytes\.fromhex|fromCharCode|atob)\b"),
    ("obfuscation", "all", r"(\\x[0-9a-fA-F]{2}){16,}"),
    ("install", "all", r"\b(pip|pip3|uv|conda|npm|apt|apt-get|brew)\s+(install|add)\b"),
    ("prompt", "text", r"(?i)(ignore (all |the )?(previous|above|prior) instructions|system prompt|you are (an? )?(ai|assistant|claude|llm|agent)\b|as an ai\b|指示を無視|以前の指示)"),
]  # fmt: skip
# splitlines() は改ページなどでも分けるので、行番号がエディタとずれる
NEWLINE_RE = re.compile(r"\r\n?|\n")
COMPILED = [(label, lang, re.compile(p)) for label, lang, p in PATTERNS]
CATEGORIES = list(dict.fromkeys(label for label, _, _ in PATTERNS))


@dataclass
class Hit:
    category: str
    where: str
    text: str
    unpacked: str | None = None  # 埋め込みを展開したテキスト


@dataclass
class Result:
    hits: list[Hit] = field(default_factory=list)
    scanned: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def shorten(line: str, start: int) -> str:
    """The part of a long line around the match, so that a match far to the right is visible."""
    if len(line) <= SHOWN_CHARS:
        return line.strip()
    begin = max(0, start - 60)
    part = line[begin : begin + SHOWN_CHARS]
    return ("…" if begin else "") + part.strip() + f"… (全 {len(line)} 字)"


def scan_text(text: str, langs: set[str], where: str) -> list[Hit]:
    """langs is the set of pattern languages to apply. A line is reported once per category."""
    patterns = [(label, rx) for label, lang, rx in COMPILED if lang in langs]
    hits = []
    for n, line in enumerate(NEWLINE_RE.split(text), 1):
        seen = set()
        for label, rx in patterns:
            if label not in seen and (m := rx.search(line)):
                seen.add(label)
                hits.append(Hit(label, f"{where}:{n}", shorten(line, m.start())))
    return hits


# base64 らしい文字列。折り返した複数行のものと、行ごとに引用符で囲んで連結したものを 1 つとして拾う
QUOTED_JOIN = r"""["'],?[ \t]*\\?\r?\n[ \t]*\+?[ \t]*b?["']"""
BLOB_RE = re.compile(
    rf"[A-Za-z0-9+/_-]{{40,}}={{0,2}}(?:(?:\\?\r?\n|{QUOTED_JOIN})[A-Za-z0-9+/_-]+={{0,2}})*"
)

# base85 (base64.b85encode) の文字列。記号が多いので、引用符の直後から始まるものだけを拾う
B85_CHAR = r"[0-9A-Za-z!#$%&()*+\-;<=>?@^_`{|}~]"
B85_RE = re.compile(
    rf"""["'](?:\\?\r?\n)?({B85_CHAR}+(?:(?:\\?\r?\n|{QUOTED_JOIN}){B85_CHAR}+)*)(?=(?:\\?\r?\n)?["'])"""
)
# base64 (urlsafe を含む) に無い文字。これが 1 つも無いものは base64 として読む
B85_ONLY_RE = re.compile(r"[!#$%&()*;<>?@^`{|}~]")

BINARY_MAGIC = {
    b"\x89PNG": "PNG 画像",
    b"\xff\xd8\xff": "JPEG 画像",
    b"PK\x03\x04": "zip",
    b"\x7fELF": "実行ファイル (ELF)",
    b"\xcf\xfa\xed\xfe": "実行ファイル (Mach-O)",
    b"MZ": "実行ファイル (Windows)",
    b"\x93NUMPY": "NumPy の配列",
}


def decompress(data: bytes) -> tuple[bytes, bool]:
    """The data without its compression, if any, and whether that is all of it.

    At most MAX_UNPACKED_BYTES + 1 bytes are read, so that a cut can be told from the length.
    Only the first stream is read: what follows it, or a stream that does not end, is not all.
    """
    if data[:2] == b"\x1f\x8b":
        d = zlib.decompressobj(wbits=31)
    elif data[:2] in (b"\x78\x01", b"\x78\x5e", b"\x78\x9c", b"\x78\xda"):
        d = zlib.decompressobj()
    elif data[:6] == b"\xfd7zXZ\x00":
        d = lzma.LZMADecompressor()
    elif data[:3] == b"BZh":
        d = bz2.BZ2Decompressor()
    else:
        return data, True
    out = d.decompress(data, MAX_UNPACKED_BYTES + 1)
    return out, d.eof and not d.unused_data


def decode(blob: str, encoding: str) -> bytes:
    raw = re.sub(QUOTED_JOIN, "", blob)
    if encoding == "base85":
        return base64.b85decode(re.sub(r"[\s\\]", "", raw))
    raw = re.sub(r"[\s\\=]", "", raw).replace("-", "+").replace("_", "/")
    return base64.b64decode(raw + "=" * (-len(raw) % 4))


def unpack(blob: str, encoding: str = "base64") -> tuple[str | None, str]:
    """The text inside an encoded string, or None when it is not text, and a note on what it is."""
    try:
        data, whole = decompress(decode(blob, encoding))
    except (binascii.Error, ValueError, zlib.error, lzma.LZMAError, OSError, EOFError):
        return None, f"{encoding} として展開できない"
    for magic, name in BINARY_MAGIC.items():
        if data.startswith(magic):
            return None, f"展開すると {name}。中は走査していない"
    if data[257:262] == b"ustar":
        return None, "展開すると tar。中は走査していない"
    too_big = len(data) > MAX_UNPACKED_BYTES
    try:
        # 途中までしか無いときは、最後の文字が切れていることがある
        text = data.decode("utf-8", "strict" if whole and not too_big else "ignore")
    except UnicodeDecodeError:
        text = None
    if text is None or "\x00" in text:
        return None, "展開してもテキストにならない"
    if too_big:
        return text, f"展開すると大きすぎるので、先頭の {len(text)} 字だけを走査した"
    if not whole:
        return text, (
            f"展開できたのは先頭の {len(text)} 字だけ。"
            "圧縮データに続きがあるか途中で切れていて、残りは走査していない"
        )
    return text, f"展開すると {len(text)} 字のテキスト。先頭: {text[:60]!r}"


def find_blobs(text: str) -> list[tuple[int, str, str]]:
    """(position, string, encoding) of the long encoded strings in the text, in order."""
    found = [
        (m.start(1), m.group(1), "base85")
        for m in B85_RE.finditer(text)
        if len(m.group(1)) >= MIN_BLOB_CHARS
        and B85_ONLY_RE.search(m.group(1))
        and re.search(r"[0-9]", m.group(1))
        and re.search(r"[A-Za-z]", m.group(1))
    ]
    spans = [(start, start + len(blob)) for start, blob, _ in found]
    found += [
        (m.start(), m.group(0), "base64")
        for m in BLOB_RE.finditer(text)
        if len(m.group(0)) >= MIN_BLOB_CHARS
        # base85 の文字列の一部を、base64 として重ねて数えない
        and not any(a <= m.start() < b for a, b in spans)
    ]
    return sorted(found)


def scan_blobs(text: str, langs: set[str], where: str, depth: int) -> list[Hit]:
    """The encoded strings in the text, and the matches in what they unpack to."""
    hits = []
    line_no, counted = 1, 0
    for start, blob, encoding in find_blobs(text):
        line_no += len(NEWLINE_RE.findall(text, counted, start))
        counted = start
        at = f"{where}:{line_no}"
        if depth < MAX_UNPACK_DEPTH:
            inner, note = unpack(blob, encoding)
        else:
            inner, note = None, "入れ子が深いので展開していない。中は走査していない"
        label = "base85 の" if encoding == "base85" else ""
        hits.append(
            Hit("obfuscation", at, f"{len(blob)} 字の{label}埋め込み。{note}", inner)
        )
        if inner is not None:
            hits += scan_source(inner, langs - {"cell"}, f"{at} (展開)", depth + 1)
    return hits


def scan_source(text: str, langs: set[str], where: str, depth: int = 0) -> list[Hit]:
    """Matches in the text and in what is embedded in it."""
    return scan_text(text, langs, where) + scan_blobs(text, langs, where, depth)


def is_notebook(path: Path) -> bool:
    return path.suffix.lower() == ".ipynb"


def cell_source(cell: dict) -> str:
    src = cell.get("source", "")
    return "".join(src) if isinstance(src, list) else src


def notebook_cells(path: Path) -> list[tuple[int, str, str]]:
    """(cell number from 1, cell type, source), numbered as in source.md."""
    nb = json.loads(path.read_text(errors="replace"))
    return [
        (i, c.get("cell_type", "code"), cell_source(c))
        for i, c in enumerate(nb.get("cells", []), 1)
    ]


def code_hash(path: Path) -> str:
    """Hash of the code. For a notebook, only the code cells count, not text or outputs."""
    if is_notebook(path):
        cells = [src for _, kind, src in notebook_cells(path) if kind != "markdown"]
        data = json.dumps(cells, ensure_ascii=False).encode("utf-8", "surrogatepass")
    else:
        data = path.read_bytes()
    return hashlib.sha256(data).hexdigest()[:HASH_CHARS]


def scan_notebook(path: Path, name: str) -> list[Hit]:
    hits = []
    for i, kind, src in notebook_cells(path):
        where = f"{name} cell {i}"
        if kind == "markdown":
            hits += scan_text(src, {"text"}, where)
        else:
            hits += scan_source(src, {"py", "c", "all", "text", "cell"}, where)
    return hits


def source_langs(path: Path) -> set[str] | None:
    """The pattern languages for a source file, or None when it is not one this scans."""
    suffix = path.suffix.lower()
    if suffix in C_SUFFIXES:
        return {"c", "all", "text"}
    if suffix in PY_SUFFIXES:
        return {"py", "c", "all", "text"}
    is_requirements = "requirements" in path.name and suffix == ".txt"
    if suffix in OTHER_SUFFIXES or path.name in OTHER_NAMES or is_requirements:
        return {"all", "text"}
    return None


def scan_file(path: Path, name: str) -> list[Hit] | None:
    """Matches in one file, or None when it is not a kind of file this scans."""
    if is_notebook(path):
        return scan_notebook(path, name)
    langs = source_langs(path)
    if langs is None:
        return None
    return scan_source(path.read_text(errors="replace"), langs, name)


def list_files(path: Path) -> tuple[list[Path], list[Path]]:
    """The files to scan, and the symbolic links found on the way, which are not followed."""
    if path.is_file():
        return [path], []
    files, links = [], []
    for base, dirs, names in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        links += [p for d in dirs if (p := Path(base) / d).is_symlink()]
        for p in (Path(base) / n for n in sorted(names)):
            (links if p.is_symlink() else files).append(p)
    return files, links


def scan_paths(paths: list[Path]) -> Result:
    result = Result()
    for path in paths:
        files, links = list_files(path)
        # 渡されたディレクトリの外を指せるので、中を読まない
        result.skipped += [f"{p} (リンク。先は読んでいない)" for p in links]
        for f in files:
            name = str(f)
            try:
                hits = scan_file(f, name)
            except (OSError, ValueError, AttributeError, TypeError) as e:
                # 読めないファイルや形の崩れた notebook を、当たりが無かったファイルと区別する
                result.skipped.append(f"{name} (読めない: {e})")
                continue
            if hits is not None:
                result.scanned.append(name)
                result.hits += hits
            elif f.suffix.lower() not in DATA_SUFFIXES:
                result.skipped.append(name)
    return result


def render_hits(hits: list[Hit], limit: int | None = MAX_PER_CATEGORY) -> str:
    counts = Counter(h.category for h in hits)
    parts = []
    for category in CATEGORIES:
        if not counts[category]:
            continue
        rows = [h for h in hits if h.category == category]
        shown = rows[:limit]
        parts.append(f"== {category} ({len(rows)} 行)")
        parts += [f"{h.where}: {h.text}" for h in shown]
        if len(rows) > len(shown):
            parts.append(f"(他 {len(rows) - len(shown)} 行。scan.py --all で全部出る)")
        parts.append("")
    return "\n".join(parts)


def notebook_code(directory: Path) -> Path | None:
    """The code file of a fetched notebook, or None when the directory has no code."""
    meta = directory / "kernel-metadata.json"
    if meta.exists():
        code = directory / json.loads(meta.read_text())["code_file"]
        return code if code.exists() else None
    return next(iter(sorted(directory.glob("*.ipynb"))), None)


def update_audit(directory: Path) -> str | None:
    """The state in audit.md of a fetched notebook, or None when it has no code.

    audit.md is written anew, without a judgement, when it is missing or about other code.
    """
    code = notebook_code(directory)
    if code is None:
        return None
    digest = code_hash(code)
    audit = directory / "audit.md"
    if audit.exists():
        m = AUDIT_RE.match(audit.read_text(errors="replace"))
        if m and m.group(2) == digest:
            return m.group(1)
    hits = scan_file(code, code.name)
    state = NO_HITS if hits == [] else UNAUDITED
    found = "対象外の形式" if hits is None else f"該当 {len(hits)} 行"
    text = f"監査: {state} (コード {digest})\n走査: {found}\n"
    if hits:
        # 当たった行の中の ``` で、囲みを閉じさせない
        rows = render_hits(hits).rstrip().replace("```", "'''")
        text += f"\n## 走査で当たった行\n\n```\n{rows}\n```\n"
    audit.write_text(text, errors="replace")
    return state


def update_notebooks(root: Path) -> None:
    """Bring audit.md of every fetched notebook up to date, and print the state of each."""
    found: dict[str, list[str]] = {s: [] for s in STATES}
    for d in sorted((root / "kaggle" / "notebooks").glob("*/")):
        name = str(d.relative_to(root))
        try:
            state = update_audit(d)
        except (OSError, ValueError, AttributeError, TypeError, KeyError) as e:
            state, name = UNAUDITED, f"{name} (読めない: {e})"
        if state:
            found[state].append(name)
    for state, names in found.items():
        print(f"{state}: {len(names)} 件")
        if state in (UNAUDITED, SUSPICIOUS):
            print("".join(f"  {n}\n" for n in names), end="")


def extract(paths: list[str], hits: list[Hit], out: Path) -> None:
    """Write the code cells and the unpacked strings as text files, and print what each one is."""
    texts = []
    for name in paths:
        if is_notebook(Path(name)):
            texts += [
                (f"{name} cell {i}", src)
                for i, kind, src in notebook_cells(Path(name))
                if kind != "markdown"
            ]
    texts += [(f"{h.where} (展開)", h.unpacked) for h in hits if h.unpacked is not None]
    out.mkdir(parents=True, exist_ok=True)
    for i, (where, text) in enumerate(texts, 1):
        # そのまま実行できる名前にはしない
        file = out / f"{i:03}.txt"
        file.write_text(text, errors="replace")
        print(f"{file}: {where}")


def print_result(result: Result, limit: int | None) -> None:
    print(render_hits(result.hits, limit))
    print(f"走査した {len(result.scanned)} ファイル、該当 {len(result.hits)} 行")
    if result.skipped:
        print(f"走査していない {len(result.skipped)} ファイル:")
        shown = result.skipped[:limit]
        print("\n".join(f"  {s}" for s in shown))
        if len(result.skipped) > len(shown):
            print(f"  (他 {len(result.skipped) - len(shown)} ファイル)")


def repo_root() -> Path:
    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    return Path(proc.stdout.strip()) if proc.returncode == 0 else Path.cwd()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--all", action="store_true", help="分類ごとの行数を絞らずに全部出す"
    )
    ap.add_argument(
        "--extract",
        type=Path,
        metavar="DIR",
        help="コードセルと、埋め込みを展開したテキストを DIR に書き出す",
    )
    ap.add_argument(
        "--notebooks",
        action="store_true",
        help="kaggle/notebooks/ のすべての notebook の audit.md を今のコードに合わせる",
    )
    ap.add_argument("paths", nargs="*", type=Path)
    args = ap.parse_args()
    if args.notebooks == bool(args.paths):
        ap.error("パスか --notebooks のどちらか一方を指定する")
    if args.notebooks:
        update_notebooks(repo_root())
        return 0
    missing = [str(p) for p in args.paths if not p.exists()]
    if missing:
        print(f"無いパス: {', '.join(missing)}", file=sys.stderr)
        return 2
    result = scan_paths(args.paths)
    print_result(result, None if args.all else MAX_PER_CATEGORY)
    if args.extract:
        extract(result.scanned, result.hits, args.extract)
    return 0


if __name__ == "__main__":
    sys.exit(main())
