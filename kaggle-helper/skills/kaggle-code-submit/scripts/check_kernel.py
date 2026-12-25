#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Check a Kaggle kernel directory before `kaggle kernels push`.

Usage:
    uv run check_kernel.py [--role sub|deps] <kernel dir> ...

--role sub (default) is the submission notebook: internet off, competition attached,
packages installed offline. --role deps is the notebook that builds the wheelhouse with
internet on.

Prints one line per finding, prefixed with ERROR or WARN, and exits 1 when any ERROR is
found. Nothing is pushed or run.
"""

import argparse
import json
import re
import sys
from pathlib import Path

RETIRED = {"NvidiaTeslaP100", "TpuV38", "Tpu1VmV38", "TpuV232", "TpuV2256"}
REQUIRED = ["id", "title", "code_file", "language", "kernel_type"]


def slugify(title: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", title.lower())).strip("-")


def as_bool(value) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    return None


def notebook_source(path: Path) -> str:
    if path.suffix != ".ipynb":
        return path.read_text(errors="replace")
    nb = json.loads(path.read_text())
    return "\n".join(
        "".join(c["source"]) if isinstance(c["source"], list) else c["source"]
        for c in nb.get("cells", [])
        if c.get("cell_type") == "code"
    )


def check(kdir: Path, role: str) -> list[str]:
    out: list[str] = []
    meta_path = kdir / "kernel-metadata.json"
    if not meta_path.exists():
        return [f"ERROR {kdir}: kernel-metadata.json がない"]
    meta = json.loads(meta_path.read_text())

    for key in REQUIRED:
        if not meta.get(key):
            out.append(f"ERROR {key} が空")

    title, kid = meta.get("title", ""), meta.get("id", "")
    if len(title) > 50:
        out.append(f"ERROR title が {len(title)} 文字。50 文字を超えると push が 400 になる")
    if kid and title and kid.split("/")[-1] != slugify(title):
        out.append(
            f"WARN id の slug '{kid.split('/')[-1]}' が title から作られる slug '{slugify(title)}' と違う。"
            "違うと push が失敗するか、別の kernel ができる"
        )

    internet = as_bool(meta.get("enable_internet"))
    if role == "sub":
        if internet is None:
            out.append("ERROR enable_internet を false と明記する (既定値の解釈が資料で割れている)")
        elif internet:
            out.append("ERROR enable_internet が true。提出用は false にする")
        if not meta.get("competition_sources"):
            out.append("ERROR competition_sources が空。提出できない")
    elif internet is not True:
        out.append("ERROR deps 用は enable_internet を true にする")

    gpu = as_bool(meta.get("enable_gpu"))
    shape = meta.get("machine_shape")
    if gpu and not shape:
        out.append("WARN enable_gpu が true だが machine_shape が無い。GPU の種類を明記する (例 NvidiaTeslaT4)")
    if shape in RETIRED:
        out.append(f"WARN machine_shape {shape} は廃止済みで、別のアクセラレータに振り替えられる")
    if not meta.get("docker_image"):
        out.append(
            "WARN docker_image が無い。Kaggle のイメージは約 2 週間ごとに更新されるので、"
            "deps と提出で同じイメージに固定する"
        )
    if meta.get("kernel_sources"):
        out.append(
            "WARN kernel_sources は常に最新版を指す。deps を固定したいときは Dataset にして版を Pin する"
        )

    code_file = kdir / meta.get("code_file", "")
    if not meta.get("code_file") or not code_file.exists():
        out.append(f"ERROR code_file {meta.get('code_file')!r} が無い")
        return out
    if code_file.suffix == ".ipynb":
        nb = json.loads(code_file.read_text())
        if not nb.get("metadata", {}).get("kernelspec"):
            out.append("ERROR ipynb に metadata.kernelspec が無い。非対話の実行で失敗する")

    src = notebook_source(code_file)
    if role == "sub":
        for m in re.finditer(r"pip install[^\n]*", src):
            line = m.group(0)
            if "--no-index" not in line:
                out.append(f"ERROR オフラインで通らない pip install: {line.strip()[:100]}")
        if "submission" not in src and "install_deps" not in src:
            out.append("WARN submission の書き出しが見当たらない")
        if re.search(r"glob\([^)]*/kaggle/input[^)]*\*\*", src) or re.search(r"rglob\(", src):
            out.append("WARN /kaggle/input を再帰的に走査している。コンペのデータが大きいと数分かかる")
        if re.search(r"^\s*assert\s", src, re.M):
            out.append("WARN 素の assert がある。再実行で落ちると原因の出ない Scoring Error になる")
        if "HF_HUB_OFFLINE" not in src and re.search(r"from_pretrained\(", src):
            out.append("WARN from_pretrained を使うなら HF_HUB_OFFLINE=1 か local_files_only=True を付ける")
    for m in sorted(set(re.findall(r"/kaggle/input/[A-Za-z0-9_.\-]+", src))):
        out.append(f"WARN パスの直書き {m}。マウント先の形が変わることがあるので探して解決する")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", choices=["sub", "deps"], default="sub")
    ap.add_argument("dirs", nargs="+", type=Path)
    args = ap.parse_args()
    failed = False
    for d in args.dirs:
        findings = check(d, args.role)
        print(f"== {d} ({args.role})")
        print("\n".join(findings) if findings else "OK")
        failed |= any(f.startswith("ERROR") for f in findings)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
