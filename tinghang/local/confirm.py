"""本地确认：列出等待确认的不可逆动作，由用户在自己的电脑上同意或拒绝。

这是确认闸门的用户一侧。它使用设备密钥，与智能体使用的密钥不同，
所以确认只能在用户的电脑上做出。语音播报和全局快捷键做好之后，会取代这个命令行入口。

启动：uv run python -m tinghang.local.confirm
"""

from __future__ import annotations

from typing import Any

import httpx

from tinghang import config


class ConfirmClient:
    def __init__(self) -> None:
        self.client = httpx.Client(
            base_url=config.CLOUD_URL,
            headers={"X-API-Key": config.require("TINGHANG_DEVICE_KEY")},
            timeout=20,
            trust_env=False,
        )

    def pending(self) -> list[dict[str, Any]]:
        response = self.client.get("/device/pending", params={"device_id": config.DEVICE_ID})
        response.raise_for_status()
        return response.json()["pending"]

    def decide(self, job_id: str, approve: bool) -> dict[str, Any]:
        response = self.client.post("/device/confirm", json={"job_id": job_id, "approve": approve})
        response.raise_for_status()
        return response.json()["job"]


def main() -> None:
    client = ConfirmClient()
    pending = client.pending()
    if not pending:
        print("没有等待确认的动作。")
        return
    for job in pending:
        print()
        print(job["result"]["preview_text"])
        answer = input("确认执行吗？输入 y 同意，其他任意内容拒绝：").strip().lower()
        decided = client.decide(job["job_id"], answer == "y")
        print("已同意，正在执行。" if decided["status"] == "confirmed" else "已拒绝，不会执行。")


if __name__ == "__main__":
    main()
