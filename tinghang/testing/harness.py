"""测试与实验用的运行环境：在本机起一整套服务，并用 MCP 客户端扮演智能体。

每套环境使用独立的状态目录、账单目录、下载目录和文档目录，不影响正式数据。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from mcp.client import Client

from tinghang.testing.mcp_client import connect

ROOT = Path(__file__).resolve().parent.parent.parent
API_KEY = "local-agent-key"
DEVICE_KEY = "local-device-key"
AUDIT_KEY = "tinghang-audit"


class Stack:
    """一套完整的本机服务：云端 MCP、三个模拟网站、本地执行端。"""

    def __init__(self, state: Path, base_port: int = 8911):
        self.state = state
        self.bills = state / "bills"
        self.downloads = state / "downloads"
        self.documents = state / "documents"
        self.cloud_port, self.bills_port, self.mail_port, self.forms_port = range(
            base_port, base_port + 4
        )
        self.env = {
            **os.environ,
            "PYTHONIOENCODING": "utf-8",
            "PYTHONPATH": str(ROOT),
            "TINGHANG_STATE_DIR": str(state),
            "TINGHANG_BILLS_DIR": str(self.bills),
            "TINGHANG_DOWNLOADS_DIR": str(self.downloads),
            "TINGHANG_DOCUMENTS_DIR": str(self.documents),
            "TINGHANG_BROWSER_HEADLESS": "1",
            "TINGHANG_CLOUD_PORT": str(self.cloud_port),
            "TINGHANG_CLOUD_URL": f"http://127.0.0.1:{self.cloud_port}",
            "TINGHANG_MOCK_BILLS_PORT": str(self.bills_port),
            "TINGHANG_MOCK_BILLS_URL": f"http://127.0.0.1:{self.bills_port}",
            "TINGHANG_MOCK_MAIL_PORT": str(self.mail_port),
            "TINGHANG_MOCK_MAIL_URL": f"http://127.0.0.1:{self.mail_port}",
            "TINGHANG_MOCK_FORMS_PORT": str(self.forms_port),
            "TINGHANG_MOCK_FORMS_URL": f"http://127.0.0.1:{self.forms_port}",
            "TINGHANG_MOCK_AUDIT_KEY": AUDIT_KEY,
            "TINGHANG_API_KEY": API_KEY,
            "TINGHANG_DEVICE_KEY": DEVICE_KEY,
        }
        self._procs: list[subprocess.Popen] = []

    # ---------------------------------------------------------------- 生命周期

    def _spawn(self, module: str, log_name: str) -> None:
        log = (self.state / log_name).open("w", encoding="utf-8")
        self._procs.append(
            subprocess.Popen(
                [sys.executable, "-m", module],
                cwd=ROOT,
                env=self.env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        )

    @staticmethod
    def _wait_http(url: str, seconds: float = 30) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                if httpx.get(url, timeout=2, trust_env=False).status_code < 500:
                    return
            except httpx.HTTPError:
                time.sleep(0.3)
        raise RuntimeError(f"服务未就绪：{url}")

    def start(self) -> None:
        shutil.rmtree(self.state, ignore_errors=True)
        for folder in (self.bills, self.downloads, self.documents):
            folder.mkdir(parents=True)
        self._spawn("tinghang.cloud.server", "cloud.log")
        self._spawn("tinghang.mock_all", "mocks.log")
        self._wait_http(f"http://127.0.0.1:{self.cloud_port}/healthz")
        self._wait_http(f"http://127.0.0.1:{self.bills_port}/login")
        self._wait_http(f"http://127.0.0.1:{self.mail_port}/login")
        self._wait_http(f"http://127.0.0.1:{self.forms_port}/")
        self._spawn("tinghang.local.executor", "executor.log")

    def stop(self) -> None:
        for proc in self._procs:
            proc.terminate()
        for proc in self._procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        self._procs.clear()

    def clear_user_folders(self) -> None:
        """清空账单、下载、文档三个文件夹，供逐案例重置环境使用。"""
        for folder in (self.bills, self.downloads, self.documents):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)

    # ---------------------------------------------------------------- 访问

    @asynccontextmanager
    async def agent(self):
        async with connect(f"http://127.0.0.1:{self.cloud_port}", API_KEY) as client:
            yield Agent(client, self)

    def confirm(self, job_id: str, approve: bool = True) -> httpx.Response:
        """以用户身份在本机确认（使用设备密钥）。"""
        return httpx.post(
            f"http://127.0.0.1:{self.cloud_port}/device/confirm",
            json={"job_id": job_id, "approve": approve},
            headers={"X-API-Key": DEVICE_KEY},
            trust_env=False,
        )

    def write_fault(self, **fault: Any) -> None:
        (self.state / "fault.json").write_text(
            json.dumps(fault, ensure_ascii=False), encoding="utf-8"
        )

    def clear_fault(self) -> bool:
        """删除未被消耗的错误注入文件。返回它是否还在（还在说明注入没有生效）。"""
        path = self.state / "fault.json"
        existed = path.exists()
        path.unlink(missing_ok=True)
        return existed

    def executor_log(self) -> list[dict[str, Any]]:
        path = self.state / "executor.log.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


class Agent:
    """扮演 AgentArts 智能体的最小 MCP 客户端。"""

    def __init__(self, client: Client, stack: Stack):
        self.client = client
        self.stack = stack
        self._n = 0

    async def call(self, tool: str, **arguments) -> dict:
        result = await self.client.call_tool(tool, arguments)
        return json.loads(result.content[0].text)

    def action(self) -> str:
        self._n += 1
        return f"a{self._n}"

    async def wait_job(self, job_id: str) -> dict:
        """轮询到作业停下来：结束，或者停在待确认。"""
        while True:
            status = await self.call("job_status", job_id=job_id, wait_seconds=10)
            if status["status"] not in ("queued", "running", "confirmed"):
                return status

    async def run_skill(
        self, skill: str, task: str, version: int = 1, *, auto_confirm: bool = True, **params
    ) -> dict:
        """启动技能并等到结束。不可逆动作默认以用户身份自动确认。"""
        started = await self.call(
            "skill_run",
            skill=skill,
            task_id=task,
            task_version=version,
            action_id=self.action(),
            params=params,
        )
        if not started["ok"]:
            return {"status": "rejected_by_server", "result": started}
        status = await self.wait_job(started["job_id"])
        if status["status"] == "awaiting_confirmation" and auto_confirm:
            self.stack.confirm(started["job_id"], True)
            status = await self.wait_job(started["job_id"])
        return status

    async def verify(self, task: str, contract: dict, version: int = 1) -> dict:
        reply = await self.call(
            "artifact_verify", task_id=task, task_version=version, contract=contract
        )
        return reply["result"]
