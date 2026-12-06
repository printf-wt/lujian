"""操作日志与撤销。

技能对文件系统的每一次改动都先记入任务的操作日志；覆盖已有文件前先备份。
撤销时按相反顺序逐条还原：新建的文件删除，移动的文件移回，被覆盖的文件恢复。
可以撤销整个任务，也可以只撤销其中某个技能的改动（用于验证不通过后的返工）。
"""

from __future__ import annotations

import json
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from tinghang import config

# 当前正在执行的动作。单台设备上的动作串行执行，由执行端在每个动作开始前设置。
_current: dict[str, str] = {}


def set_current(action_id: str, skill: str) -> None:
    _current.update(action_id=action_id, skill=skill)


def _journal_file(task_id: str) -> Path:
    directory = config.state_dir() / "journal"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / (re.sub(r"[^\w\-]", "_", task_id) + ".jsonl")


def _append(task_id: str, entry: dict[str, Any]) -> None:
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), **_current, **entry}
    with _journal_file(task_id).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def entries(task_id: str) -> list[dict[str, Any]]:
    path = _journal_file(task_id)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def will_create(task_id: str, path: Path) -> None:
    """登记即将新建的文件。若该位置已有文件，先备份，撤销时恢复原文件。"""
    if path.exists():
        backup = config.backups_dir() / f"{uuid.uuid4().hex}{path.suffix}"
        shutil.copy2(path, backup)
        _append(task_id, {"op": "overwrite", "path": str(path), "backup": str(backup)})
    else:
        _append(task_id, {"op": "create", "path": str(path)})


def move(task_id: str, source: Path, target: Path) -> None:
    """移动文件并登记。目标位置的父目录不存在时新建，并登记以便撤销时清理。"""
    for parent in reversed([p for p in [target.parent, *target.parent.parents] if not p.exists()]):
        parent.mkdir()
        _append(task_id, {"op": "mkdir", "path": str(parent)})
    if target.exists():
        will_create(task_id, target)  # 备份后再让位
        target.unlink()
    _append(task_id, {"op": "move", "source": str(source), "target": str(target)})
    shutil.move(str(source), str(target))


def _revert(entry: dict[str, Any]) -> tuple[str | None, str | None]:
    """还原一条记录。返回 (已还原的说明, 未能还原的原因)，至多一个非空。"""
    op = entry["op"]
    if op == "create":
        path = Path(entry["path"])
        if path.exists():
            path.unlink()
            return f"已删除新建的文件 {path.name}", None
        return None, None
    if op == "overwrite":
        path, backup = Path(entry["path"]), Path(entry["backup"])
        if not backup.exists():
            return None, f"{path.name} 的备份已不存在，无法恢复"
        shutil.copy2(backup, path)
        backup.unlink()
        return f"已恢复被覆盖的文件 {path.name}", None
    if op == "move":
        source, target = Path(entry["source"]), Path(entry["target"])
        if not target.exists():
            return None, f"{target.name} 已不在原处，无法移回"
        if source.exists():
            return None, f"{source.name} 的原位置已被占用，无法移回"
        shutil.move(str(target), str(source))
        return f"已把 {target.name} 移回原位置并恢复原名 {source.name}", None
    if op == "mkdir":
        path = Path(entry["path"])
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
            return f"已删除新建的文件夹 {path.name}", None
        return None, None
    return None, f"未知的操作类型 {op}"


def undo(task_id: str, skill: str | None = None) -> dict[str, Any]:
    """撤销任务的文件改动。skill 非空时只撤销该技能的改动。

    返回逐条说明和未能还原的项目。未能还原的记录保留在日志中。
    """
    restored: list[str] = []
    problems: list[str] = []
    remaining: list[dict[str, Any]] = []
    for entry in reversed(entries(task_id)):
        if skill is not None and entry.get("skill") != skill:
            remaining.append(entry)
            continue
        try:
            done, problem = _revert(entry)
        except OSError as exc:
            done, problem = None, f"{entry.get('path') or entry.get('target')}：{exc}"
        if problem:
            problems.append(problem)
            remaining.append(entry)
        elif done:
            restored.append(done)
    remaining.reverse()
    path = _journal_file(task_id)
    if remaining:
        path.write_text(
            "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in remaining), encoding="utf-8"
        )
    else:
        path.unlink(missing_ok=True)
    return {"restored": restored, "problems": problems}
