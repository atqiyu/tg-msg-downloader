"""通用小工具：文件名清理、大小格式化。"""

from __future__ import annotations

import os
import re

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_filename(name: str, fallback: str = "file", max_length: int = 150) -> str:
    """清理文件名，确保在 Windows/macOS/Linux 上都能安全落盘。"""
    original = (name or "").strip()
    # 只取最后一段，防止路径穿越
    name = original.replace("\\", "/").split("/")[-1]
    name = _INVALID_CHARS.sub("_", name)
    # Windows 不允许文件名以点或空格结尾，也不允许 "." / ".."
    name = name.strip().rstrip(". ")
    if not name or name in {".", ".."}:
        name = fallback

    stem, ext = os.path.splitext(name)
    if stem.upper() in _RESERVED_NAMES:
        name = f"_{name}"

    if len(name) > max_length:
        stem, ext = os.path.splitext(name)
        if len(ext) > 20:
            name = name[:max_length]
        else:
            keep = max(1, max_length - len(ext))
            name = stem[:keep] + ext

    return name or fallback


def format_size(size) -> str:
    """把字节数格式化为易读字符串。"""
    if size is None:
        return "未知"
    try:
        value = float(size)
    except (TypeError, ValueError):
        return str(size)
    if value < 1024:
        return f"{int(value)} B"
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024:
            return f"{value:.1f} {unit}"
    return f"{value:.1f} PB"
