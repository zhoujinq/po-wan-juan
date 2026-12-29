#!/usr/bin/env python3
"""把 po-wan-juan/ 技能目录打包为可安装 zip，并输出 SHA-256。只依赖标准库。

用法：
    python tools/build_skill_zip.py --version 2.1.4 --out <输出目录>

默认输出到仓库内 dist/（已被 gitignore）。打包内容不含 __pycache__ 与个人数据。
"""

from __future__ import annotations

import argparse
import re
import hashlib
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKILL = REPO / "po-wan-juan"


def build(version: str, out_dir: Path) -> tuple[Path, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"po-wan-juan-skill-v{version}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(SKILL.rglob("*")):
            if (
                file.is_file()
                and "__pycache__" not in file.parts
                and file.suffix.lower() not in {".pyc", ".pyo"}
                and file.name not in {".DS_Store", "Thumbs.db"}
            ):
                zf.write(file, Path("po-wan-juan") / file.relative_to(SKILL))
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (out_dir / f"{target.name}.sha256").write_text(
        f"{digest}  {target.name}\n", encoding="utf-8"
    )
    return target, digest


def current_version() -> str:
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8-sig")
    match = re.search(r"^# 破万卷（v(\d+\.\d+\.\d+)）\s*$", text, re.MULTILINE)
    if not match:
        raise ValueError("无法从 po-wan-juan/SKILL.md 标题读取当前版本")
    return match.group(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="打包破万卷 Skill 安装 zip")
    parser.add_argument("--version", default=None, help="默认读取 po-wan-juan/SKILL.md 中的版本")
    parser.add_argument("--out", default=str(REPO / "dist"))
    args = parser.parse_args()
    version = args.version if args.version is not None else current_version()
    target, digest = build(version, Path(args.out).expanduser().resolve())
    print(f"ok: {target}")
    print(f"sha256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())