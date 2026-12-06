"""状态快照：在动手之前记录各位置的文件清单和内容哈希。

快照属于验证一侧。事后验证"内容没有被改动""其他文件没有被碰过"
"撤销后恢复原状"时，都以它为基准，而不是听执行者说自己做了什么。
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

HASH_LIMIT = 20 * 1024 * 1024  # 超过此大小的文件只记录大小，不计算哈希
RECURSIVE_ROOTS = {"bills", "documents"}  # 下载文件夹只看顶层，避免扫描用户的大量无关文件


def file_hash(path: Path) -> str | None:
    if path.stat().st_size > HASH_LIMIT:
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_root(name: str, root: Path) -> dict[str, dict[str, Any]]:
    files = root.rglob("*") if name in RECURSIVE_ROOTS else root.iterdir()
    listing: dict[str, dict[str, Any]] = {}
    for path in files:
        try:
            if path.is_file():
                listing[path.relative_to(root).as_posix()] = {
                    "size": path.stat().st_size,
                    "sha256": file_hash(path),
                }
        except OSError:
            continue  # 正在被占用或无权读取的文件不纳入快照
    return listing


def _file(evidence_dir: Path, name: str) -> Path:
    return evidence_dir / f"snapshot_{name}.json"


def exists(evidence_dir: Path, name: str) -> bool:
    return _file(evidence_dir, name).is_file()


def take(roots: dict[str, Path], evidence_dir: Path, name: str) -> None:
    data = {
        "taken_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "taken_ts": time.time(),
        "roots": {root_name: list_root(root_name, root) for root_name, root in roots.items()},
    }
    _file(evidence_dir, name).write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def load(evidence_dir: Path, name: str) -> dict[str, Any] | None:
    path = _file(evidence_dir, name)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
