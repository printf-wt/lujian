"""任务队列与状态存储（SQLite）。

三张表：
- tasks：每个任务的当前版本号和暂停状态。版本号是可中断协议的核心，
  目标变更或暂停都会提升版本，旧版本的动作一律作废。
- jobs：下发给本地执行端的作业。同一任务内动作编号唯一，重复到达返回已有作业。
- evidence：执行端回传的证据（来源账单字段、文件信息），供验证和追问使用。
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

# 作业状态
QUEUED = "queued"  # 排队
RUNNING = "running"  # 运行
DONE = "done"  # 完成
FAILED = "failed"  # 失败
NEEDS_REVIEW = "needs_review"  # 待核对（需要用户决定，例如同名文件）
STALE = "stale"  # 作废（任务版本已过期）
CANCELLED = "cancelled"  # 已取消（暂停时中止）
AWAITING = "awaiting_confirmation"  # 待确认（不可逆动作已生成预览，等用户在本地确认）
CONFIRMED = "confirmed"  # 已确认（等待执行端执行）
REJECTED = "rejected"  # 用户拒绝

STATUS_TEXT = {
    QUEUED: "排队",
    RUNNING: "运行",
    DONE: "完成",
    FAILED: "失败",
    NEEDS_REVIEW: "待核对",
    STALE: "作废",
    CANCELLED: "已取消",
    AWAITING: "待确认",
    CONFIRMED: "已确认",
    REJECTED: "用户拒绝",
}
FINAL = {DONE, FAILED, NEEDS_REVIEW, STALE, CANCELLED, REJECTED}
PENDING = (QUEUED, AWAITING, CONFIRMED)  # 尚未执行完、暂停或改目标时应作废的状态

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    paused INTEGER NOT NULL DEFAULT 0,
    pause_reason TEXT,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    task_version INTEGER NOT NULL,
    action_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    params TEXT NOT NULL,
    status TEXT NOT NULL,
    result TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    UNIQUE (task_id, action_id)
);
CREATE TABLE IF NOT EXISTS evidence (
    evidence_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    item TEXT,
    data TEXT NOT NULL,
    created REAL NOT NULL
);
"""


class StaleVersion(Exception):
    """调用方使用的任务版本已过期。"""

    def __init__(self, given: int, current: int):
        super().__init__(f"任务版本 {given} 已过期，当前版本为 {current}")
        self.given = given
        self.current = current


class TaskPaused(Exception):
    """任务处于暂停状态，需先恢复。"""


class Store:
    def __init__(self, path: Path | str):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.executescript(SCHEMA)
            self._db.commit()

    # ---------- 任务 ----------

    def _task(self, task_id: str) -> sqlite3.Row | None:
        return self._db.execute(
            "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()

    def task_state(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._task(task_id)
            if row is None:
                return None
            return {
                "task_id": task_id,
                "version": row["version"],
                "paused": bool(row["paused"]),
                "pause_reason": row["pause_reason"],
            }

    def pause_task(self, task_id: str, reason: str) -> dict[str, Any]:
        """暂停任务：提升版本号，取消排队中的作业。

        运行中的作业由执行端在下一个步骤边界发现版本变化后自行中止。
        """
        now = time.time()
        with self._lock:
            row = self._task(task_id)
            if row is None:
                raise KeyError(task_id)
            new_version = row["version"] + 1
            self._db.execute(
                "UPDATE tasks SET version = ?, paused = 1, pause_reason = ?, updated = ? "
                "WHERE task_id = ?",
                (new_version, reason, now, task_id),
            )
            cancelled = self._db.execute(
                "UPDATE jobs SET status = ?, updated = ? WHERE task_id = ? AND status IN (?, ?, ?)",
                (CANCELLED, now, task_id, *PENDING),
            ).rowcount
            self._db.commit()
            running = [
                self._job_dict(r)
                for r in self._db.execute(
                    "SELECT * FROM jobs WHERE task_id = ? AND status = ?",
                    (task_id, RUNNING),
                )
            ]
            done = [
                self._job_dict(r)
                for r in self._db.execute(
                    "SELECT * FROM jobs WHERE task_id = ? AND status = ? ORDER BY updated",
                    (task_id, DONE),
                )
            ]
        return {
            "task_id": task_id,
            "new_version": new_version,
            "cancelled_queued": cancelled,
            "running": running,
            "done": done,
        }

    def resume_task(self, task_id: str, task_version: int) -> dict[str, Any]:
        with self._lock:
            row = self._task(task_id)
            if row is None:
                raise KeyError(task_id)
            if task_version != row["version"]:
                raise StaleVersion(task_version, row["version"])
            self._db.execute(
                "UPDATE tasks SET paused = 0, pause_reason = NULL, updated = ? "
                "WHERE task_id = ?",
                (time.time(), task_id),
            )
            self._db.commit()
        return {"task_id": task_id, "version": task_version, "paused": False}

    # ---------- 作业 ----------

    @staticmethod
    def _job_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "job_id": row["job_id"],
            "device_id": row["device_id"],
            "task_id": row["task_id"],
            "task_version": row["task_version"],
            "action_id": row["action_id"],
            "kind": row["kind"],
            "name": row["name"],
            "params": json.loads(row["params"]),
            "status": row["status"],
            "status_text": STATUS_TEXT[row["status"]],
            "result": json.loads(row["result"]) if row["result"] else None,
            "created": row["created"],
            "updated": row["updated"],
        }

    def submit_job(
        self,
        *,
        device_id: str,
        task_id: str,
        task_version: int,
        action_id: str,
        kind: str,
        name: str,
        params: dict[str, Any],
    ) -> tuple[dict[str, Any], bool]:
        """提交作业，返回 (作业, 是否新建)。

        - 同一任务内动作编号重复：返回已有作业，不重复执行。
        - 版本低于当前版本：抛出 StaleVersion。
        - 版本高于当前版本：视为目标已变更，提升任务版本。
        - 任务暂停中：抛出 TaskPaused。
        """
        now = time.time()
        with self._lock:
            existing = self._db.execute(
                "SELECT * FROM jobs WHERE task_id = ? AND action_id = ?",
                (task_id, action_id),
            ).fetchone()
            if existing is not None:
                return self._job_dict(existing), False

            task = self._task(task_id)
            if task is None:
                self._db.execute(
                    "INSERT INTO tasks (task_id, version, paused, updated) VALUES (?, ?, 0, ?)",
                    (task_id, task_version, now),
                )
            else:
                if task_version < task["version"]:
                    raise StaleVersion(task_version, task["version"])
                if task["paused"]:
                    raise TaskPaused(task_id)
                if task_version > task["version"]:
                    self._db.execute(
                        "UPDATE tasks SET version = ?, updated = ? WHERE task_id = ?",
                        (task_version, now, task_id),
                    )
                    self._db.execute(
                        "UPDATE jobs SET status = ?, updated = ? "
                        "WHERE task_id = ? AND status IN (?, ?, ?)",
                        (STALE, now, task_id, *PENDING),
                    )

            job_id = "job-" + uuid.uuid4().hex[:12]
            self._db.execute(
                "INSERT INTO jobs (job_id, device_id, task_id, task_version, action_id, "
                "kind, name, params, status, created, updated) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job_id,
                    device_id,
                    task_id,
                    task_version,
                    action_id,
                    kind,
                    name,
                    json.dumps(params, ensure_ascii=False),
                    QUEUED,
                    now,
                    now,
                ),
            )
            self._db.commit()
            return self.get_job(job_id), True  # type: ignore[return-value]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            return self._job_dict(row) if row else None

    def claim_next(self, device_id: str) -> dict[str, Any] | None:
        """执行端取下一个作业。单台设备串行：有运行中的作业时不再下发。

        取出时核对任务版本，过期的作业直接标记为作废。
        """
        now = time.time()
        with self._lock:
            busy = self._db.execute(
                "SELECT 1 FROM jobs WHERE device_id = ? AND status = ?",
                (device_id, RUNNING),
            ).fetchone()
            if busy:
                return None
            rows = self._db.execute(
                "SELECT * FROM jobs WHERE device_id = ? AND status IN (?, ?) ORDER BY created",
                (device_id, QUEUED, CONFIRMED),
            ).fetchall()
            for row in rows:
                task = self._task(row["task_id"])
                if task is None or row["task_version"] != task["version"]:
                    self._db.execute(
                        "UPDATE jobs SET status = ?, updated = ? WHERE job_id = ?",
                        (STALE, now, row["job_id"]),
                    )
                    continue
                if task["paused"]:
                    continue
                self._db.execute(
                    "UPDATE jobs SET status = ?, updated = ? WHERE job_id = ?",
                    (RUNNING, now, row["job_id"]),
                )
                self._db.commit()
                return self.get_job(row["job_id"])
            self._db.commit()
            return None

    def report_job(
        self,
        job_id: str,
        status: str,
        result: dict[str, Any],
        evidence: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if status not in FINAL and status != AWAITING:
            raise ValueError(f"非终态：{status}")
        now = time.time()
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row is None:
                raise KeyError(job_id)
            if row["status"] != RUNNING:
                # 已有终态，重复回传不覆盖。
                return self._job_dict(row)
            self._db.execute(
                "UPDATE jobs SET status = ?, result = ?, updated = ? WHERE job_id = ?",
                (status, json.dumps(result, ensure_ascii=False), now, job_id),
            )
            for item in evidence or []:
                self._db.execute(
                    "INSERT OR REPLACE INTO evidence "
                    "(evidence_id, task_id, job_id, kind, item, data, created) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        item["evidence_id"],
                        row["task_id"],
                        job_id,
                        item["kind"],
                        item.get("item"),
                        json.dumps(item["data"], ensure_ascii=False),
                        now,
                    ),
                )
            self._db.commit()
            return self.get_job(job_id)  # type: ignore[return-value]

    # ---------- 确认闸门 ----------

    def pending_confirmations(self, device_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [
                self._job_dict(r)
                for r in self._db.execute(
                    "SELECT * FROM jobs WHERE device_id = ? AND status = ? ORDER BY created",
                    (device_id, AWAITING),
                )
            ]

    def confirm_job(self, job_id: str, approve: bool) -> dict[str, Any]:
        """记录用户在本地做出的决定。只有待确认的作业可以被确认或拒绝。"""
        now = time.time()
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row is None:
                raise KeyError(job_id)
            if row["status"] != AWAITING:
                raise ValueError(f"作业当前状态为{STATUS_TEXT[row['status']]}，不在待确认状态")
            result = json.loads(row["result"]) if row["result"] else {}
            result["decision"] = "approved" if approve else "rejected"
            result["decided_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            if not approve:
                result["message"] = "用户没有同意，动作未执行。"
            self._db.execute(
                "UPDATE jobs SET status = ?, result = ?, updated = ? WHERE job_id = ?",
                (
                    CONFIRMED if approve else REJECTED,
                    json.dumps(result, ensure_ascii=False),
                    now,
                    job_id,
                ),
            )
            self._db.commit()
            return self.get_job(job_id)  # type: ignore[return-value]

    # ---------- 证据 ----------

    def find_evidence(
        self,
        task_id: str,
        *,
        evidence_id: str | None = None,
        item: str | None = None,
        kind: str | None = None,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM evidence WHERE task_id = ?"
        args: list[Any] = [task_id]
        if evidence_id:
            sql += " AND evidence_id = ?"
            args.append(evidence_id)
        if item:
            sql += " AND item = ?"
            args.append(item)
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        sql += " ORDER BY created"
        with self._lock:
            return [
                {
                    "evidence_id": r["evidence_id"],
                    "task_id": r["task_id"],
                    "job_id": r["job_id"],
                    "kind": r["kind"],
                    "item": r["item"],
                    "data": json.loads(r["data"]),
                }
                for r in self._db.execute(sql, args)
            ]
