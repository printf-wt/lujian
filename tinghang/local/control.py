"""本地控制：暂停、确认、拒绝。交互客户端的快捷键和命令行都调用这里。

本地暂停分两步，顺序很重要：
1. 先在本机写下暂停标记。执行端在每个步骤边界先看这个标记，看到就立刻停，
   这一步不经过网络，不依赖云端是否响应。
2. 再通知云端提升任务版本，使排队中和待确认的动作作废，智能体随后得知任务已暂停。
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import httpx

from tinghang import config


def _client() -> httpx.Client:
    return httpx.Client(
        base_url=config.CLOUD_URL,
        headers={"X-API-Key": config.require("TINGHANG_DEVICE_KEY")},
        timeout=20,
        trust_env=False,
    )


def current_file() -> Path:
    return config.state_dir() / "current_job.json"


def pause_flag(task_id: str) -> Path:
    return config.state_dir() / ("pause_" + re.sub(r"[^\w\-]", "_", task_id) + ".flag")


def current_job() -> dict[str, Any] | None:
    """执行端正在执行的动作。空闲时返回 None。"""
    try:
        return json.loads(current_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def is_paused_locally(task_id: str, task_version: int) -> bool:
    """本机是否对这个任务版本下了暂停。新版本的动作会清除过期的标记。"""
    flag = pause_flag(task_id)
    try:
        paused_version = int(flag.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return False
    if task_version <= paused_version:
        return True
    flag.unlink(missing_ok=True)
    return False


def pause_current(reason: str = "用户按下了暂停键") -> dict[str, Any]:
    """暂停正在执行的任务。返回 {paused, task_id, name, pressed_at, cloud}。"""
    pressed_at = time.time()
    job = current_job()
    if job is None:
        return {"paused": False, "message": "现在没有正在执行的动作。", "pressed_at": pressed_at}
    pause_flag(job["task_id"]).write_text(
        f"{job['task_version']} {pressed_at}", encoding="utf-8"
    )
    cloud: dict[str, Any] = {}
    try:
        with _client() as client:
            response = client.post(
                "/device/pause", json={"task_id": job["task_id"], "reason": reason}
            )
            response.raise_for_status()
            cloud = response.json()
    except httpx.HTTPError as exc:
        # 云端暂时联系不上也不影响本机已经停下。
        cloud = {"error": f"{type(exc).__name__}"}
    return {
        "paused": True,
        "task_id": job["task_id"],
        "name": job["name"],
        "pressed_at": pressed_at,
        "cloud": cloud,
    }


def main() -> None:
    """命令行入口：python -m tinghang.local.control pause，输出 JSON。"""
    import sys

    if sys.argv[1:] == ["pause"]:
        print(json.dumps(pause_current(), ensure_ascii=False))
    else:
        print("用法：python -m tinghang.local.control pause", file=sys.stderr)
        sys.exit(2)


def pending() -> list[dict[str, Any]]:
    """等待用户确认的不可逆动作。"""
    with _client() as client:
        response = client.get("/device/pending", params={"device_id": config.DEVICE_ID})
        response.raise_for_status()
        return response.json()["pending"]


def decide(job_id: str, approve: bool) -> dict[str, Any] | None:
    """同意或拒绝一个待确认的动作。动作已不在待确认状态时返回 None。"""
    with _client() as client:
        response = client.post("/device/confirm", json={"job_id": job_id, "approve": approve})
        if response.status_code == 409:
            return None
        response.raise_for_status()
        return response.json()["job"]


if __name__ == "__main__":
    main()
