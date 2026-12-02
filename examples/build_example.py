#!/usr/bin/env python3
"""用标准库重新生成虚构示例：占位 PNG 与每日投喂 zip，并校验虚构日摘。不读取任何真实数据。

第6轮同步：日摘-虚构示例.md 为「个人认知教练」写法（正文＝判断与长进，标题清单在
非正文「今日材料」）；coach-profile-虚构示例.json 为全虚构画像示例（真实画像只放
本地数据目录 profile/coach-profile.json，绝不进公开仓库）。生成后用 validate-daily
校验虚构日摘，保证示例始终通过新格式禁用语句检查。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import struct
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
FOLDER = HERE / "每日投喂-虚构示例"


def make_png(path: Path, width: int = 96, height: int = 64) -> None:
    """生成上下两色块的虚构占位图（无任何真实内容）。"""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    top = (240, 234, 220)
    bottom = (120, 140, 160)
    raw = b"".join(
        b"\x00" + bytes(top if y < height // 2 else bottom) * width
        for y in range(height)
    )
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def make_zip() -> Path:
    target = HERE / "每日投喂-虚构示例.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(FOLDER.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(FOLDER).as_posix())
    return target


def validate_example_daily() -> None:
    """第6轮：生成后校验虚构日摘（新格式禁用语句＋≤400字），不通过即报错退出。"""
    script = HERE.parent / "po-wan-juan" / "scripts" / "powanjuan.py"
    spec = importlib.util.spec_from_file_location("pwj_for_example", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    daily = HERE / "日摘-虚构示例.md"
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = module.command_validate_daily(SimpleNamespace(file=str(daily), limit=400))
    result = json.loads(buffer.getvalue())
    if code != 0 or not result.get("ok"):
        raise SystemExit(f"虚构日摘未通过 validate-daily：{result.get('violations') or result.get('error')}")
    print(f"ok: 日摘-虚构示例.md 正文 {result['count_non_whitespace']} 字，violations=[]")


def main() -> None:
    make_png(FOLDER / "附件" / "示意图.png")
    target = make_zip()
    print(f"ok: {target}")
    validate_example_daily()


if __name__ == "__main__":
    main()