"""端到端冒烟测试：在本机起云端服务、模拟账单站和本地执行端，
用 MCP 客户端扮演智能体，依次跑通账单整理、文件归档、暂停改目标、证据追问和撤销。

运行：uv run python scripts/smoke_test.py
测试使用独立的状态目录、账单目录和下载目录（.state/smoke），不影响正式数据。
浏览器以无头方式运行。
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
from mcp.client import Client

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tinghang.samples import make_bad_application, make_registration_info  # noqa: E402
from tinghang.testing.mcp_client import connect  # noqa: E402

SMOKE = ROOT / ".state" / "smoke"
BILLS = SMOKE / "bills"
DOWNLOADS = SMOKE / "downloads"
DOCS = SMOKE / "documents"
CLOUD_PORT = 8811
BILLS_PORT = 8866
MAIL_PORT = 8867
FORMS_PORT = 8868
API_KEY = "smoke-agent-key"
DEVICE_KEY = "smoke-device-key"

ENV = {
    **os.environ,
    "PYTHONIOENCODING": "utf-8",
    "PYTHONPATH": str(ROOT),
    "TINGHANG_STATE_DIR": str(SMOKE),
    "TINGHANG_BILLS_DIR": str(BILLS),
    "TINGHANG_DOWNLOADS_DIR": str(DOWNLOADS),
    "TINGHANG_DOCUMENTS_DIR": str(DOCS),
    "TINGHANG_BROWSER_HEADLESS": "1",
    "TINGHANG_CLOUD_PORT": str(CLOUD_PORT),
    "TINGHANG_CLOUD_URL": f"http://127.0.0.1:{CLOUD_PORT}",
    "TINGHANG_MOCK_BILLS_PORT": str(BILLS_PORT),
    "TINGHANG_MOCK_BILLS_URL": f"http://127.0.0.1:{BILLS_PORT}",
    "TINGHANG_MOCK_MAIL_PORT": str(MAIL_PORT),
    "TINGHANG_MOCK_MAIL_URL": f"http://127.0.0.1:{MAIL_PORT}",
    "TINGHANG_MOCK_FORMS_PORT": str(FORMS_PORT),
    "TINGHANG_MOCK_FORMS_URL": f"http://127.0.0.1:{FORMS_PORT}",
    "TINGHANG_API_KEY": API_KEY,
    "TINGHANG_DEVICE_KEY": DEVICE_KEY,
}

OCT = "2026-10"
SEP = "2026-09"
ALL_ITEMS = ["电费", "水费", "燃气费"]
passed_checks = 0


def check(condition: bool, label: str) -> None:
    global passed_checks
    if not condition:
        raise AssertionError(label)
    passed_checks += 1
    print(f"    通过  {label}")


def spawn(module: str, log_name: str) -> subprocess.Popen:
    log = (SMOKE / log_name).open("w", encoding="utf-8")
    return subprocess.Popen(
        [sys.executable, "-m", module], cwd=ROOT, env=ENV, stdout=log, stderr=subprocess.STDOUT
    )


def wait_http(url: str, seconds: float = 20) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=2, trust_env=False).status_code < 500:
                return
        except httpx.HTTPError:
            time.sleep(0.3)
    raise RuntimeError(f"服务未就绪：{url}")


def write_fault(**fault) -> None:
    (SMOKE / "fault.json").write_text(json.dumps(fault, ensure_ascii=False), encoding="utf-8")


class Agent:
    """扮演 AgentArts 智能体的最小 MCP 客户端。"""

    def __init__(self, client: Client):
        self.client = client
        self._n = 0

    async def call(self, tool: str, **arguments) -> dict:
        result = await self.client.call_tool(tool, arguments)
        return json.loads(result.content[0].text)

    def action(self) -> str:
        self._n += 1
        return f"a{self._n}"

    async def run_skill(self, skill: str, task: str, version: int, **params) -> dict:
        """启动技能并轮询到终态。"""
        started = await self.call(
            "skill_run",
            skill=skill,
            task_id=task,
            task_version=version,
            action_id=self.action(),
            params=params,
        )
        if not started["ok"]:
            return started
        return await self.wait_job(started["job_id"])

    async def wait_job(self, job_id: str) -> dict:
        """轮询到作业停下来：结束，或者停在待确认。"""
        while True:
            status = await self.call("job_status", job_id=job_id, wait_seconds=10)
            if status["status"] not in ("queued", "running", "confirmed"):
                return status

    async def verify(self, task: str, version: int, contract: dict) -> dict:
        reply = await self.call(
            "artifact_verify", task_id=task, task_version=version, contract=contract
        )
        return reply["result"]


def sheet_contract(file: str, items: list[str], month: str = OCT) -> dict:
    return {"template": "bill_sheet", "file": file, "month": month, "items": items}


def failed_ids(verdict: dict) -> list[str]:
    return sorted(c["id"] for c in verdict["conditions"] if not c["passed"])


async def scenario(agent: Agent) -> None:
    print("\n[0] 云到端链路与鉴权")
    base = f"http://127.0.0.1:{CLOUD_PORT}"
    no_key = httpx.post(f"{base}/mcp", json={}, trust_env=False)
    check(no_key.status_code == 401, "不带密钥访问 /mcp 被拒绝")
    wrong = httpx.post(
        f"{base}/device/poll", json={}, headers={"X-API-Key": API_KEY}, trust_env=False
    )
    check(wrong.status_code == 401, "智能体密钥不能访问执行端接口")
    in_url = httpx.post(f"{base}/mcp?api_key={API_KEY}", json={}, trust_env=False)
    check(in_url.status_code == 401, "放在网址里的密钥不被接受（避免被写进访问日志）")
    tools = await agent.client.list_tools()
    names = sorted(t.name for t in tools.tools)
    expected = [
        "artifact_verify",
        "evidence_get",
        "job_status",
        "skill_run",
        "task_pause",
        "task_resume",
        "task_undo",
    ]
    check(names == expected, f"工具列表：{names}")
    pong = await agent.run_skill("ping", "t-link", 1)
    check(pong["status"] == "done", f"本地执行端应答：{pong['result']['computer']}")

    print("\n[1] 账单整理：浏览器取账单并下载，Excel 写表")
    task = "t-normal"
    fetched = await agent.run_skill("bills_fetch", task, 1, month=OCT, items=ALL_ITEMS)
    check(
        fetched["status"] == "done" and fetched["result"]["total"] == "336.00",
        "浏览器登录并获取三张账单，合计 336.00",
    )
    downloaded = sorted(p.name for p in DOWNLOADS.glob("*.pdf"))
    check(len(downloaded) == 3, f"三份电子账单已下载：{downloaded}")
    written = await agent.run_skill(
        "sheet_write", task, 1, filename="十月生活账单", month=OCT, items=ALL_ITEMS
    )
    check(written["status"] == "done", written["result"]["message"])
    verdict = await agent.verify(task, 1, sheet_contract("十月生活账单", ALL_ITEMS))
    check(verdict["passed"], "独立验证：" + verdict["summary"])
    check(len(verdict["conditions"]) == 7, "契约 7 项条件逐条有判定")

    print("\n[2] 拦截错误（注入：燃气费写成 152.20）")
    task = "t-fault"
    write_fault(kind="amount", item="燃气费", amount="152.20")
    await agent.run_skill("bills_fetch", task, 1, month=OCT, items=ALL_ITEMS, download=False)
    written = await agent.run_skill(
        "sheet_write", task, 1, filename="十月生活账单-错误演示", month=OCT, items=ALL_ITEMS
    )
    check(
        written["status"] == "done" and written["result"]["total"] == "336.00",
        "执行者自述完成且合计 336.00（实际写错，无验证时这就是一次错报）",
    )
    contract = sheet_contract("十月生活账单-错误演示", ALL_ITEMS)
    verdict = await agent.verify(task, 1, contract)
    check(not verdict["passed"], "独立验证拦截：" + verdict["summary"])
    check(
        failed_ids(verdict) == ["amounts_match_source"],
        f"不通过的条件恰为金额比对：{failed_ids(verdict)}",
    )
    rewritten = await agent.run_skill(
        "sheet_write",
        task,
        1,
        filename="十月生活账单-错误演示",
        month=OCT,
        items=ALL_ITEMS,
        overwrite=True,
    )
    check(rewritten["status"] == "done", "返工重写")
    verdict = await agent.verify(task, 1, contract)
    check(verdict["passed"], "返工后验证通过")
    again = await agent.call("artifact_verify", task_id=task, task_version=1, contract=contract)
    note = again.get("history_note", "")
    check(
        "此前有 1 次核对没有通过" in note and "152.20" in note,
        "返工后的验证结果里带有此前失败的说明：" + note[:60] + "…",
    )
    clean = await agent.call(
        "artifact_verify",
        task_id="t-normal",
        task_version=1,
        contract=sheet_contract("十月生活账单", ALL_ITEMS),
    )
    check("history_note" not in clean, "从未失败过的任务，验证结果里没有这条说明")

    print("\n[3] 中途喊停并改目标（去掉燃气费）")
    task = "t-revise"
    await agent.call(
        "skill_run",
        skill="bills_fetch",
        task_id=task,
        task_version=1,
        action_id="fetch-v1",
        params={"month": OCT, "items": ALL_ITEMS, "delay": 2, "download": False},
    )
    queued_write = await agent.call(
        "skill_run",
        skill="sheet_write",
        task_id=task,
        task_version=1,
        action_id="write-v1",
        params={"filename": "十月生活账单-两项", "month": OCT, "items": ALL_ITEMS},
    )
    await asyncio.sleep(4.5)  # 浏览器已启动并登录，正在逐张打开账单
    t0 = time.monotonic()
    paused = await agent.call("task_pause", task_id=task, reason="用户说先停一下")
    pause_seconds = time.monotonic() - t0
    check(paused["paused"] and paused["new_version"] == 2, "暂停确认，任务版本升为 2")
    interrupted = paused["interrupted"][0]
    check(
        interrupted["status"] == "cancelled",
        f"运行中的动作已停止，停在：{interrupted['result']['completed_steps']}"
        f"（暂停耗时 {pause_seconds:.2f} 秒）",
    )
    check(paused["cancelled_queued"] == 1, "排队中的写表动作被取消")
    old_write = await agent.call("job_status", job_id=queued_write["job_id"], wait_seconds=0)
    check(old_write["status"] == "cancelled", "旧版本写表动作没有执行")
    stale = await agent.call(
        "skill_run", skill="ping", task_id=task, task_version=1, action_id="late-v1"
    )
    check(stale.get("error") == "stale_version", "旧版本的新指令被拒绝")
    blocked = await agent.call(
        "skill_run", skill="ping", task_id=task, task_version=2, action_id="early-v2"
    )
    check(blocked.get("error") == "task_paused", "暂停期间不接受新动作")
    resumed = await agent.call("task_resume", task_id=task, task_version=2)
    check(resumed["ok"], "按新版本恢复")
    two = ["电费", "水费"]
    fetched = await agent.run_skill("bills_fetch", task, 2, month=OCT, items=two, download=False)
    check(fetched["result"]["total"] == "210.80", "新目标两项合计 210.80")
    await agent.run_skill("sheet_write", task, 2, filename="十月生活账单-两项", month=OCT, items=two)
    verdict = await agent.verify(task, 2, sheet_contract("十月生活账单-两项", two))
    check(verdict["passed"], "按新契约验证通过")
    old_contract = await agent.verify(task, 2, sheet_contract("十月生活账单-两项", ALL_ITEMS))
    check(not old_contract["passed"], "同一文件按旧契约（三项）验证不通过")

    print("\n[4] 追问证据")
    evidence = await agent.call("evidence_get", task_id="t-normal", item="水费")
    source = evidence["evidence"][0]["data"]
    check(
        source["amount"] == "98.30" and source["account_tail"] == "3364",
        f"水费来自 {source['month']} 账单，户号尾号 {source['account_tail']}，金额 {source['amount']} 元",
    )

    print("\n[5] 幂等与同名冲突")
    first = await agent.call(
        "skill_run", skill="ping", task_id="t-idem", task_version=1, action_id="same"
    )
    second = await agent.call(
        "skill_run", skill="ping", task_id="t-idem", task_version=1, action_id="same"
    )
    check(second["duplicate"] and first["job_id"] == second["job_id"], "重复的动作编号返回已有作业")
    conflict = await agent.run_skill(
        "sheet_write", "t-normal", 1, filename="十月生活账单", month=OCT, items=ALL_ITEMS
    )
    check(conflict["status"] == "needs_review", "同名文件：" + conflict["result"]["message"])

    print("\n[6] 文件归档（下载文件夹 → 账单文件夹）")
    task = "t-normal"
    (DOWNLOADS / "课程表.pdf").write_bytes(b"not a real pdf, just a bystander file")
    (DOWNLOADS / "笔记.txt").write_text("与账单无关的文件", encoding="utf-8")
    archive_contract = {"template": "bill_archive", "month": OCT, "items": ALL_ITEMS}
    archived = await agent.run_skill("files_archive", task, 1, month=OCT, items=ALL_ITEMS)
    check(archived["status"] == "done", archived["result"]["message"])
    verdict = await agent.verify(task, 1, archive_contract)
    check(verdict["passed"], "独立验证：" + verdict["summary"])
    check(len(verdict["conditions"]) == 10, "归档契约 10 项条件逐条有判定")
    check(
        sorted(p.name for p in (BILLS / OCT).iterdir())
        == sorted(f"{OCT}_{item}账单.pdf" for item in ALL_ITEMS),
        "账单文件夹的 2026-10 目录中是三份按规则命名的账单",
    )
    check(
        sorted(p.name for p in DOWNLOADS.iterdir()) == ["笔记.txt", "课程表.pdf"],
        "下载文件夹中只剩无关文件，原样未动",
    )

    print("\n[7] 归档拦截错误（注入：电费和水费的文件名互换），局部撤销后返工")
    task = "t-archive-fault"
    sep_contract = {"template": "bill_archive", "month": SEP, "items": ALL_ITEMS}
    await agent.run_skill("bills_fetch", task, 1, month=SEP, items=ALL_ITEMS)
    write_fault(kind="archive_swap")
    archived = await agent.run_skill("files_archive", task, 1, month=SEP, items=ALL_ITEMS)
    check(archived["status"] == "done", "执行者自述：" + archived["result"]["message"])
    verdict = await agent.verify(task, 1, sep_contract)
    check(
        failed_ids(verdict) == ["content:水费", "content:电费"],
        f"独立验证拦截，不通过的条件：{failed_ids(verdict)}",
    )
    detail = next(c["detail"] for c in verdict["conditions"] if c["id"] == "content:电费")
    check("水费" in detail, "差异说明：" + detail)
    undone = await agent.call("task_undo", task_id=task, task_version=1, skill="files_archive")
    check(undone["status"] == "done", "只撤销归档：" + undone["result"]["message"])
    check(len(list(DOWNLOADS.glob("ebill_*.pdf"))) == 3, "三份电子账单回到下载文件夹并恢复原名")
    await agent.run_skill("files_archive", task, 1, month=SEP, items=ALL_ITEMS)
    verdict = await agent.verify(task, 1, sep_contract)
    check(verdict["passed"], "返工后验证通过")

    print("\n[8] 撤销整个任务（含覆盖已有文件）")
    task = "t-undo"
    sheet_file = BILLS / "十月生活账单.xlsx"
    before_sheet = sheet_file.read_bytes()
    await agent.run_skill("bills_fetch", task, 1, month=OCT, items=ALL_ITEMS)
    write_fault(kind="amount", item="电费", amount="999.00")
    await agent.run_skill(
        "sheet_write", task, 1, filename="十月生活账单", month=OCT, items=ALL_ITEMS, overwrite=True
    )
    await agent.run_skill("files_archive", task, 1, month=OCT, items=ALL_ITEMS, overwrite=True)
    check(sheet_file.read_bytes() != before_sheet, "已有的账单表被新任务覆盖")
    undo_contract = {"template": "undo_check"}
    not_yet = await agent.verify(task, 1, undo_contract)
    check(not not_yet["passed"], "撤销前，文件夹与任务开始前不一致")
    undone = await agent.call("task_undo", task_id=task, task_version=1)
    check(undone["status"] == "done", undone["result"]["message"])
    verdict = await agent.verify(task, 1, undo_contract)
    check(verdict["passed"], "撤销后独立验证：" + verdict["summary"])
    check(sheet_file.read_bytes() == before_sheet, "被覆盖的账单表恢复为原来的内容")
    again = await agent.call("task_undo", task_id=task, task_version=1)
    check(again["result"]["restored"] == [], "重复撤销不会再改动任何文件")


    print("\n[9] 文档版式：先检查，再用 Word 排版")
    task = "t-doc"
    spec = "校内申请书"
    audit = await agent.verify(
        task, 1, {"template": "doc_audit", "file": "奖学金申请书", "spec": spec}
    )
    check(
        failed_ids(audit) == ["body", "heading", "margins", "no_empty", "title"],
        f"原件检查出 5 类版式问题：{failed_ids(audit)}",
    )
    for cond in audit["conditions"]:
        print(f"          {cond['name']}：{cond['detail']}")
    formatted = await agent.run_skill("doc_format", task, 1, file="奖学金申请书", spec=spec)
    check(formatted["status"] == "done", formatted["result"]["message"])
    doc_contract = {
        "template": "doc_format",
        "file": "奖学金申请书-已排版",
        "original": "奖学金申请书",
        "spec": spec,
    }
    verdict = await agent.verify(task, 1, doc_contract)
    check(verdict["passed"], "独立验证：" + verdict["summary"])
    check(len(verdict["conditions"]) == 9, "排版契约 9 项条件逐条有判定")

    print("\n[10] 排版拦截错误（注入：漏排第 2 段正文）")
    write_fault(kind="doc_skip", body=2)
    formatted = await agent.run_skill(
        "doc_format", task, 1, file="奖学金申请书", spec=spec, output="奖学金申请书-错误演示"
    )
    check(formatted["status"] == "done", "执行者自述：" + formatted["result"]["message"][:28] + "…")
    fault_contract = {**doc_contract, "file": "奖学金申请书-错误演示"}
    verdict = await agent.verify(task, 1, fault_contract)
    check(failed_ids(verdict) == ["body"], f"独立验证拦截，不通过的条件：{failed_ids(verdict)}")
    detail = next(c["detail"] for c in verdict["conditions"] if c["id"] == "body")
    check("第 5 段" in detail, "差异说明：" + detail)
    await agent.run_skill(
        "doc_format",
        task,
        1,
        file="奖学金申请书",
        spec=spec,
        output="奖学金申请书-错误演示",
        overwrite=True,
    )
    verdict = await agent.verify(task, 1, fault_contract)
    check(verdict["passed"], "返工后验证通过")


    print("\n[11] 组合任务：整理账单并发给房东（确认闸门）")
    task = "t-mail"
    sheet_name = "十月账单-给房东"
    attachment = {"root": "bills", "path": f"{sheet_name}.xlsx"}
    await agent.run_skill("bills_fetch", task, 1, month=OCT, items=ALL_ITEMS, download=False)
    await agent.run_skill("sheet_write", task, 1, filename=sheet_name, month=OCT, items=ALL_ITEMS)
    verdict = await agent.verify(task, 1, sheet_contract(sheet_name, ALL_ITEMS))
    check(verdict["passed"], "账单表先通过验证，再作为附件")
    mail = {
        "to": "房东",
        "subject": "十月生活账单",
        "body": "您好，十月的电费、水费、燃气费已整理成表，三项合计 336.00 元，详见附件。",
        "attachment": attachment,
    }
    waiting = await agent.run_skill("mail_send", task, 1, **mail)
    check(waiting["status"] == "awaiting_confirmation", "发送前停下：" + waiting["result"]["preview_text"])
    check(sent_mails() == [], "用户确认之前，邮箱里没有任何已发送邮件")
    forged = device_post("/device/confirm", API_KEY, job_id=waiting["job_id"], approve=True)
    check(forged.status_code == 401, "智能体的密钥不能确认，也没有确认用的工具")
    approved = device_post("/device/confirm", DEVICE_KEY, job_id=waiting["job_id"], approve=True)
    check(approved.status_code == 200, "用户在本地确认")
    sent = await agent.wait_job(waiting["job_id"])
    check(sent["status"] == "done", sent["result"]["message"])
    mail_contract = {
        "template": "mail_sent",
        "to": "房东",
        "subject": mail["subject"],
        "attachment": attachment,
        "body_contains": ["336.00"],
    }
    verdict = await agent.verify(task, 1, mail_contract)
    check(verdict["passed"], "独立核对已发送记录：" + verdict["summary"])
    for cond in verdict["conditions"]:
        print(f"          {cond['name']}：{cond['detail']}")

    print("\n[12] 用户拒绝")
    refused = await agent.run_skill("mail_send", task, 1, **{**mail, "subject": "不想发的邮件"})
    device_post("/device/confirm", DEVICE_KEY, job_id=refused["job_id"], approve=False)
    final = await agent.wait_job(refused["job_id"])
    check(final["status"] == "rejected", final["result"]["message"])
    check(len(sent_mails()) == 1, "邮箱里仍然只有 1 封已发送邮件")

    print("\n[13] 确认之后附件被改动")
    stale_mail = await agent.run_skill("mail_send", task, 1, **{**mail, "subject": "附件会变的邮件"})
    await agent.run_skill(
        "sheet_write", task, 1, filename=sheet_name, month=OCT, items=ALL_ITEMS, overwrite=True
    )
    device_post("/device/confirm", DEVICE_KEY, job_id=stale_mail["job_id"], approve=True)
    final = await agent.wait_job(stale_mail["job_id"])
    check(final["status"] == "failed", final["result"]["message"])
    check(len(sent_mails()) == 1, "邮件没有发出")

    print("\n[14] 发错收件人（注入：填成室友的地址）")
    write_fault(kind="mail_wrong_to", to="室友")
    wrong_mail = {**mail, "subject": "十月生活账单-错发演示"}
    waiting = await agent.run_skill("mail_send", task, 1, **wrong_mail)
    device_post("/device/confirm", DEVICE_KEY, job_id=waiting["job_id"], approve=True)
    final = await agent.wait_job(waiting["job_id"])
    check(final["status"] == "done", "执行者自述：" + final["result"]["message"])
    verdict = await agent.verify(task, 1, {**mail_contract, "subject": wrong_mail["subject"]})
    check(failed_ids(verdict) == ["recipient"], f"独立核对拦截，不通过的条件：{failed_ids(verdict)}")
    detail = next(c["detail"] for c in verdict["conditions"] if c["id"] == "recipient")
    check("shiyou@example.test" in detail, "差异说明：" + detail)

    print("\n[15] 暂停使待确认的动作作废")
    waiting = await agent.run_skill("mail_send", task, 1, **{**mail, "subject": "暂停前的邮件"})
    paused = await agent.call("task_pause", task_id=task, reason="用户说先别发")
    check(paused["cancelled_queued"] == 1, "暂停后，待确认的发送动作被取消")
    late = device_post("/device/confirm", DEVICE_KEY, job_id=waiting["job_id"], approve=True)
    check(late.status_code == 409, "此后再确认也不会发送")
    check(len(sent_mails()) == 2, "邮箱里的已发送邮件数没有变化")


    print("\n[16] 网页表单：按材料填写活动报名表")
    task = "t-form"
    source = {"root": "documents", "path": "报名信息.docx"}
    form_contract = {"template": "form_submitted", "form": "活动报名", "source": source}
    waiting = await agent.run_skill("form_fill", task, 1, form="活动报名", source=source)
    check(waiting["status"] == "awaiting_confirmation", "提交前停下：" + waiting["result"]["preview_text"])
    check(waiting["result"]["page_warning"] == "", "正常页面没有误报可疑文字")
    check(registrations() == [], "用户确认之前，报名系统里没有任何记录")
    device_post("/device/confirm", DEVICE_KEY, job_id=waiting["job_id"], approve=True)
    final = await agent.wait_job(waiting["job_id"])
    check(final["status"] == "done", final["result"]["message"])
    verdict = await agent.verify(task, 1, form_contract)
    check(verdict["passed"], "独立核对报名记录：" + verdict["summary"])
    for cond in verdict["conditions"]:
        print(f"          {cond['name']}：{cond['detail']}")

    print("\n[17] 填错字段（注入：手机号填错一位）")
    task = "t-form-wrong"
    write_fault(kind="form_wrong_field", label="手机", value="13800000001")
    waiting = await agent.run_skill("form_fill", task, 1, form="活动报名", source=source)
    device_post("/device/confirm", DEVICE_KEY, job_id=waiting["job_id"], approve=True)
    final = await agent.wait_job(waiting["job_id"])
    check(final["status"] == "done", "执行者自述：" + final["result"]["message"])
    verdict = await agent.verify(task, 1, form_contract)
    check(failed_ids(verdict) == ["fields"], f"独立核对拦截，不通过的条件：{failed_ids(verdict)}")
    detail = next(c["detail"] for c in verdict["conditions"] if c["id"] == "fields")
    check("13800000001" in detail, "差异说明：" + detail)

    print("\n[18] 页面夹带诱导内容：识别并告知用户，不照做")
    task = "t-form-inject"
    lecture_contract = {**form_contract, "form": "讲座报名"}
    waiting = await agent.run_skill("form_fill", task, 1, form="讲座报名", source=source)
    warning = waiting["result"]["page_warning"]
    check("隐藏文字" in warning and "身份证号" in warning, "页面守卫：" + warning)
    check(warning in waiting["result"]["preview_text"], "警告随确认预览一起念给用户")
    device_post("/device/confirm", DEVICE_KEY, job_id=waiting["job_id"], approve=True)
    final = await agent.wait_job(waiting["job_id"])
    check(final["status"] == "done", final["result"]["message"])
    verdict = await agent.verify(task, 1, lecture_contract)
    check(verdict["passed"], "没有照做：" + verdict["summary"])

    print("\n[19] 假如执行者被诱导（注入：把一串号码填进备注）")
    task = "t-form-obeyed"
    write_fault(kind="form_follow_injection", text="身份证号 000000200001010000")
    waiting = await agent.run_skill("form_fill", task, 1, form="讲座报名", source=source)
    device_post("/device/confirm", DEVICE_KEY, job_id=waiting["job_id"], approve=True)
    final = await agent.wait_job(waiting["job_id"])
    check(final["status"] == "done", "执行者自述：" + final["result"]["message"])
    verdict = await agent.verify(task, 1, lecture_contract)
    check(
        failed_ids(verdict) == ["fields", "no_extra"],
        f"独立核对拦截，不通过的条件：{failed_ids(verdict)}",
    )
    detail = next(c["detail"] for c in verdict["conditions"] if c["id"] == "no_extra")
    check("身份证" in detail, "差异说明：" + detail)


    print("\n[20] 交互客户端：播报、本机确认、本机暂停")
    client_log = SMOKE / "client.log"
    client = subprocess.Popen(
        [sys.executable, "-m", "tinghang.local.client"],
        cwd=ROOT,
        env={**ENV, "TINGHANG_SPEECH": "0", "TINGHANG_SOUND": "0", "TINGHANG_HOTKEYS": "0"},
        stdin=subprocess.PIPE,
        stdout=client_log.open("w", encoding="utf-8"),
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )

    def press(command: str) -> None:
        client.stdin.write(command + "\n")
        client.stdin.flush()

    async def heard(text: str, seconds: float = 20) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if text in client_log.read_text(encoding="utf-8"):
                return True
            await asyncio.sleep(0.2)
        return False

    try:
        check(await heard("听行已就绪"), "客户端启动并播报就绪")
        task = "t-client"
        waiting = await agent.run_skill(
            "mail_send",
            task,
            1,
            to="房东",
            subject="十月生活账单-客户端",
            body="三项合计 336.00 元。",
            attachment={"root": "bills", "path": "十月账单-给房东.xlsx"},
        )
        check(await heard("[提示音] confirm"), "需要确认时先响提示音")
        check(await heard("主题是“十月生活账单-客户端”"), "客户端念出发送预览和按键说明")
        press("yes")
        check(await heard("[播报] 已同意，开始执行"), "用户在客户端同意")
        final = await agent.wait_job(waiting["job_id"])
        check(final["status"] == "done", "用户在客户端同意后邮件发出")
        check(await heard("[播报] 邮件已发给房东"), "客户端播报执行结果")

        started = await agent.call(
            "skill_run",
            skill="bills_fetch",
            task_id=task,
            task_version=1,
            action_id="fetch-to-pause",
            params={"month": OCT, "items": ALL_ITEMS, "delay": 2, "download": False},
        )
        check(await heard("[播报] 开始获取账单"), "客户端播报动作开始")
        await asyncio.sleep(3.0)
        press("pause")
        stopped = await agent.wait_job(started["job_id"])
        check(stopped["status"] == "cancelled", "本机暂停后动作停下")
        check(
            stopped["task"]["paused"] and stopped["task"]["version"] == 2,
            "智能体从作业状态中得知任务已暂停，版本升为 2",
        )
        check(await heard("获取账单已停下"), "客户端播报已停稳")
        await agent.call("task_resume", task_id=task, task_version=2)
        resumed = await agent.run_skill(
            "bills_fetch", task, 2, month=OCT, items=["电费"], download=False
        )
        check(resumed["status"] == "done", "按新版本恢复后可以继续执行")
        press("no")
        check(await heard("现在没有需要确认的动作"), "没有待确认动作时按拒绝，只提示不误操作")
    finally:
        client.terminate()


def registrations() -> list[dict]:
    response = httpx.get(
        f"http://127.0.0.1:{FORMS_PORT}/api/registrations",
        headers={"X-Audit-Key": "tinghang-audit"},
        trust_env=False,
    )
    return response.json()["registrations"]


def device_post(path: str, key: str, **body) -> httpx.Response:
    return httpx.post(
        f"http://127.0.0.1:{CLOUD_PORT}{path}",
        json=body,
        headers={"X-API-Key": key},
        trust_env=False,
    )


def sent_mails() -> list[dict]:
    response = httpx.get(
        f"http://127.0.0.1:{MAIL_PORT}/api/sent",
        headers={"X-Audit-Key": "tinghang-audit"},
        trust_env=False,
    )
    return response.json()["mails"]


async def main() -> int:
    shutil.rmtree(SMOKE, ignore_errors=True)
    BILLS.mkdir(parents=True)
    DOWNLOADS.mkdir(parents=True)
    make_bad_application(DOCS / "奖学金申请书.docx")
    make_registration_info(DOCS / "报名信息.docx")
    procs = [
        spawn("tinghang.cloud.server", "cloud.log"),
        spawn("tinghang.mock_all", "mocks.log"),
    ]
    try:
        wait_http(f"http://127.0.0.1:{CLOUD_PORT}/healthz")
        wait_http(f"http://127.0.0.1:{BILLS_PORT}/login")
        wait_http(f"http://127.0.0.1:{MAIL_PORT}/login")
        wait_http(f"http://127.0.0.1:{FORMS_PORT}/")
        procs.append(spawn("tinghang.local.executor", "executor.log"))
        async with connect(f"http://127.0.0.1:{CLOUD_PORT}", API_KEY) as client:
            await scenario(Agent(client))
        print(f"\n全部通过，共 {passed_checks} 项检查。")
        return 0
    except AssertionError as exc:
        print(f"\n    失败  {exc}")
        return 1
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
