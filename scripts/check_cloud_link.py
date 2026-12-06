"""检查"公网云端服务 → 本机执行端"这条链路是否通畅。

以智能体的身份通过公网调用 MCP 服务，让本机执行一次 ping。
需要本地执行端已经启动。密钥和地址从 .env 读取，不会显示出来。

运行：uv run python scripts/check_cloud_link.py
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tinghang import config  # noqa: E402
from tinghang.testing.mcp_client import connect  # noqa: E402


async def main() -> int:
    print(f"云端地址：{config.CLOUD_URL}")
    async with connect(config.CLOUD_URL, config.require("TINGHANG_API_KEY")) as client:
        tools = await client.list_tools()
        print(f"工具：{[t.name for t in tools.tools]}")

        async def call(tool: str, **arguments) -> dict:
            result = await client.call_tool(tool, arguments)
            return json.loads(result.content[0].text)

        started_at = time.monotonic()
        started = await call(
            "skill_run",
            skill="ping",
            task_id=f"link-check-{int(time.time())}",
            task_version=1,
            action_id="ping",
        )
        if not started.get("ok"):
            print(f"启动失败：{started}")
            return 1
        status = await call("job_status", job_id=started["job_id"], wait_seconds=15)
        seconds = time.monotonic() - started_at
        if status["status"] != "done":
            print(f"本机没有应答，作业状态：{status['status_text']}。请确认本地执行端已启动。")
            return 1
        result = status["result"]
        print(f"本机应答：{result['computer']}，{result['time']}，往返 {seconds:.2f} 秒")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
