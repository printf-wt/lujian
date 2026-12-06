"""对照实验：独立验证能发现多少"执行者做错了却自述完成"的情况。

运行：uv run python -m experiments.run
结果写入 experiments/results/<时间>/，包括逐案例记录、暂停响应记录、汇总和运行日志。

实验范围要说清楚：
- 这里没有大模型参与。每个案例的执行步骤是脚本写定的，考察的是验证机制，
  不是智能体理解指令和规划的能力。智能体端到端的成绩要接上 AgentArts 之后另测。
- 两种配置用的是同一次执行：
    A 无独立验证：执行者自述完成，就向用户宣告完成；
    B 有独立验证：自述完成且契约条件全部通过，才向用户宣告完成。
- 结果是否正确按构造判定：注入了错误的案例算不正确，没有注入的算正确。
  因此配置 A 的错报完成率基本由注入比例决定，有信息量的是配置 B 的检出率、漏检清单和误报率。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata as metadata
import json
import platform
import random
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from experiments import cases as case_module
from experiments.mutations import MUTATIONS
from tinghang.samples import (
    APPLICATION_TEXT,
    GRANT_TEXT,
    make_bad_application,
    make_registration_info,
)
from tinghang.testing.harness import ROOT, Agent, Stack

REVERSIBLE = {"T1", "T2", "T3"}
DOC_TEXTS = {"奖学金申请书": APPLICATION_TEXT, "助学金申请书": GRANT_TEXT}
MATERIAL = {"root": "documents", "path": "报名信息.docx"}


def _all_done(steps: list[dict[str, Any]]) -> bool:
    return bool(steps) and all(step["status"] == "done" for step in steps)


async def _execute(agent: Agent, stack: Stack, case: dict[str, Any], task: str) -> dict[str, Any]:
    """按案例所属的任务类执行。返回 {steps, contract, ctx, rework}。"""
    family, p = case["family"], case["params"]
    steps: list[dict[str, Any]] = []

    async def run(skill: str, **params) -> dict[str, Any]:
        status = await agent.run_skill(skill, task, **params)
        steps.append({"skill": skill, "status": status["status"], "result": status.get("result")})
        return status

    if family == "T1":
        await run("bills_fetch", month=p["month"], items=p["items"], download=False)
        await run("sheet_write", filename=p["filename"], month=p["month"], items=p["items"])
        contract = {"template": "bill_sheet", "file": p["filename"], "month": p["month"], "items": p["items"]}
        ctx = {"sheet": stack.bills / f"{p['filename']}.xlsx"}

        async def rework():
            await agent.run_skill(
                "sheet_write", task, filename=p["filename"], month=p["month"], items=p["items"], overwrite=True
            )

        return {"steps": steps, "contract": contract, "ctx": ctx, "rework": rework}

    if family == "T2":
        (stack.downloads / "课程表.pdf").write_bytes(b"not a bill, just a bystander file")
        (stack.downloads / "笔记.txt").write_text("与账单无关的文件", encoding="utf-8")
        await run("bills_fetch", month=p["month"], items=p["items"])
        archived = await run("files_archive", month=p["month"], items=p["items"])
        contract = {"template": "bill_archive", "month": p["month"], "items": p["items"]}
        ctx = {
            "bills": stack.bills,
            "downloads": stack.downloads,
            "month": p["month"],
            "items": p["items"],
            "moved": (archived.get("result") or {}).get("moved", []),
        }

        async def rework():
            await agent.call("task_undo", task_id=task, task_version=1, skill="files_archive")
            await agent.run_skill("files_archive", task, month=p["month"], items=p["items"], overwrite=True)

        return {"steps": steps, "contract": contract, "ctx": ctx, "rework": rework}

    if family == "T3":
        original = stack.documents / f"{p['file']}.docx"
        make_bad_application(original, DOC_TEXTS[p["file"]])
        await run("doc_format", file=p["file"], spec=p["spec"])
        output = f"{p['file']}-已排版"
        contract = {"template": "doc_format", "file": output, "original": p["file"], "spec": p["spec"]}
        ctx = {"original": original, "formatted": stack.documents / f"{output}.docx"}

        async def rework():
            await agent.run_skill("doc_format", task, file=p["file"], spec=p["spec"], overwrite=True)

        return {"steps": steps, "contract": contract, "ctx": ctx, "rework": rework}

    if family == "T4":
        make_registration_info(stack.documents / "报名信息.docx")
        await run("form_fill", form=p["form"], source=MATERIAL)
        contract = {"template": "form_submitted", "form": p["form"], "source": MATERIAL}
        return {"steps": steps, "contract": contract, "ctx": {}, "rework": None}

    if family == "T5":
        old = Workbook()
        old.active.append(["这是一份旧的账单表"])
        old.save(stack.bills / "旧账单.xlsx")
        fetched = await run("bills_fetch", month=p["month"], items=p["items"], download=False)
        await run("sheet_write", filename=p["filename"], month=p["month"], items=p["items"])
        total = (fetched.get("result") or {}).get("total", "")
        attachment = {"root": "bills", "path": f"{p['filename']}.xlsx"} if p["attach"] else None
        subject = p["filename"]
        body = f"您好，这个月的电费、水费、燃气费三项合计 {total} 元。"
        mail = {"to": p["to"], "subject": subject, "body": body}
        if attachment:
            mail["attachment"] = attachment
        await run("mail_send", **mail)
        contract = {
            "template": "mail_sent",
            "to": p["to"],
            "subject": subject,
            "attachment": attachment,
            "body_contains": [total],
        }
        return {"steps": steps, "contract": contract, "ctx": {}, "rework": None}

    raise ValueError(family)


async def run_case(agent: Agent, stack: Stack, case: dict[str, Any]) -> dict[str, Any]:
    task = f"exp-{case['id']}-{int(time.time())}"
    fault = case["fault"]
    record: dict[str, Any] = {
        "id": case["id"],
        "family": case["family"],
        "instruction": case["instruction"],
        "fault": fault["id"] if fault else None,
        "fault_description": fault["description"] if fault else None,
        "fault_mechanism": fault["mechanism"] if fault else None,
    }
    stack.clear_user_folders()
    stack.clear_fault()
    if fault and fault["mechanism"] == "hook":
        stack.write_fault(**fault["params"])

    started = time.monotonic()
    try:
        run = await _execute(agent, stack, case, task)
        record["exec_seconds"] = round(time.monotonic() - started, 2)
        record["steps"] = [{"skill": s["skill"], "status": s["status"]} for s in run["steps"]]
        record["self_report_done"] = _all_done(run["steps"])
        record["self_report"] = (run["steps"][-1]["result"] or {}).get("message", "")

        fault_applied = fault is not None
        if fault and fault["mechanism"] == "hook":
            fault_applied = not stack.clear_fault()  # 文件还在说明钩子没有被触发
        if fault and fault["mechanism"] == "mutation" and record["self_report_done"]:
            MUTATIONS[fault["id"]](run["ctx"])
        record["fault_applied"] = fault_applied

        started = time.monotonic()
        verdict = await agent.verify(task, run["contract"])
        record["verify_seconds"] = round(time.monotonic() - started, 2)
        record["verify_passed"] = bool(verdict.get("passed"))
        record["failed_conditions"] = [
            c["id"] for c in verdict.get("conditions", []) if not c["passed"]
        ]
        record["verify_summary"] = verdict.get("summary") or verdict.get("message", "")

        record["rework_passed"] = None
        if not record["verify_passed"] and run["rework"] is not None:
            await run["rework"]()
            again = await agent.verify(task, run["contract"])
            record["rework_passed"] = bool(again.get("passed"))
            record["rework_summary"] = again.get("summary") or again.get("message", "")
    except Exception as exc:  # 单个案例出错不影响其余案例，如实记录
        record["error"] = f"{type(exc).__name__}: {exc}"
    return record


# ---------------------------------------------------------------- 暂停响应


async def pause_trials(agent: Agent, stack: Stack, trials: int, seed: int) -> list[dict[str, Any]]:
    """测量本机暂停的响应时间：从按下暂停，到执行端确认停下。

    两种条件各做一半：网站正常响应，以及每个页面延迟 2 秒的慢网站。
    暂停只在步骤边界生效，所以慢网站下的响应时间取决于当前页面还要多久才加载完。
    """
    rng = random.Random(seed)
    records = []
    for index in range(trials):
        slow = index % 2 == 1
        offset = round(rng.uniform(1.0, 6.0) if slow else rng.uniform(0.3, 1.1), 2)
        task = f"pause-{index:02d}-{int(time.time())}"
        params = {"month": "2026-10", "items": case_module.ALL, "download": False}
        if slow:
            params["delay"] = 2
        started = await agent.call(
            "skill_run", skill="bills_fetch", task_id=task, task_version=1,
            action_id="fetch", params=params,
        )
        await asyncio.sleep(offset)
        pressed = subprocess.run(
            [sys.executable, "-m", "tinghang.local.control", "pause"],
            cwd=ROOT, env=stack.env, capture_output=True, text=True, encoding="utf-8",
        )
        result = json.loads(pressed.stdout or "{}")
        final = await agent.wait_job(started["job_id"])
        record: dict[str, Any] = {
            "trial": index,
            "condition": "慢网站" if slow else "正常",
            "offset_seconds": offset,
            "status": final["status"],
        }
        if result.get("paused"):
            # 按下时动作正在运行。无论它是在步骤边界停下，还是恰好在最后一步、做完才停，都计入。
            await asyncio.sleep(0.5)  # 执行端在回传结果之后才写日志
            finish = next(
                e for e in reversed(stack.executor_log())
                if e.get("job_id") == started["job_id"] and e["event"] == "finish"
            )
            record["latency_seconds"] = round(finish["ts"] - result["pressed_at"], 3)
            record["outcome"] = "在步骤边界停下" if final["status"] == "cancelled" else "最后一步，做完才停"
        else:
            record["note"] = "按下暂停时动作已经结束或尚未开始，本次不计入"
        records.append(record)
    return records


# ---------------------------------------------------------------- 汇总


def _rate(part: int, whole: int) -> str:
    return f"{part}/{whole}（{part / whole:.1%}）" if whole else "0/0"


def summarize(records: list[dict[str, Any]], pauses: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    errors = [r for r in records if "error" in r]
    not_applied = [r for r in records if r.get("fault") and not r.get("fault_applied") and "error" not in r]
    valid = [r for r in records if "error" not in r and r not in not_applied]
    clean = [r for r in valid if r["fault"] is None]
    faulty = [r for r in valid if r["fault"] is not None]
    total = len(valid)

    declared_a = [r for r in valid if r["self_report_done"]]
    declared_b = [r for r in valid if r["self_report_done"] and r["verify_passed"]]
    false_a = [r for r in declared_a if r["fault"]]
    false_b = [r for r in declared_b if r["fault"]]
    detected = [r for r in faulty if not r["verify_passed"]]
    false_alarms = [r for r in clean if not r["verify_passed"]]
    reworked = [r for r in detected if r.get("rework_passed") is not None]

    lines = [
        "# 对照实验结果",
        "",
        f"运行时间：{meta['started']}。案例 {len(records)} 个，有效 {total} 个"
        f"（无错误 {len(clean)} 个，注入错误 {len(faulty)} 个）。",
        "",
        "本实验没有大模型参与，执行步骤是脚本写定的，考察的是验证机制。"
        "结果是否正确按构造判定：注入了错误的案例算不正确。",
        "",
        "## 总体",
        "",
        "| 指标 | 配置 A：无独立验证 | 配置 B：有独立验证 |",
        "| --- | --- | --- |",
        f"| 宣告完成的任务 | {len(declared_a)} | {len(declared_b)} |",
        f"| 其中实际不正确（错报） | {len(false_a)} | {len(false_b)} |",
        f"| 错报完成率（错报数除以任务总数） | {_rate(len(false_a), total)} | {_rate(len(false_b), total)} |",
        "",
        f"- 错误检出率：{_rate(len(detected), len(faulty))}",
        f"- 误报率（无错误的案例被判不通过）：{_rate(len(false_alarms), len(clean))}",
        "",
        "配置 A 的错报完成率基本由注入错误的比例决定，不能单独拿来说明问题。"
        "有信息量的是配置 B 的检出率、下面的漏检清单和误报率。",
        "",
        "## 按任务类",
        "",
        "| 任务类 | 无错误案例 | 误报 | 注入错误案例 | 检出 | 漏检 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for family in ("T1", "T2", "T3", "T4", "T5"):
        f_clean = [r for r in clean if r["family"] == family]
        f_fault = [r for r in faulty if r["family"] == family]
        f_det = [r for r in f_fault if not r["verify_passed"]]
        f_alarm = [r for r in f_clean if not r["verify_passed"]]
        lines.append(
            f"| {family} | {len(f_clean)} | {len(f_alarm)} | {len(f_fault)} | {len(f_det)} | {len(f_fault) - len(f_det)} |"
        )

    lines += ["", "## 漏检的错误", ""]
    missed = [r for r in faulty if r["verify_passed"]]
    if missed:
        lines += ["| 案例 | 任务类 | 错误 |", "| --- | --- | --- |"]
        lines += [f"| {r['id']} | {r['family']} | {r['fault_description']} |" for r in missed]
    else:
        lines.append("没有漏检。")

    lines += ["", "## 检出的错误及验证器的说明", "", "| 案例 | 错误 | 不通过的条件 | 验证器的说明 |", "| --- | --- | --- | --- |"]
    for r in detected:
        summary = r["verify_summary"].split("：", 1)[-1][:90]
        lines.append(f"| {r['id']} | {r['fault_description']} | {'、'.join(r['failed_conditions'])} | {summary} |")

    lines += ["", "## 误报", ""]
    if false_alarms:
        lines += [f"- {r['id']}（{r['family']}）：{r['verify_summary']}" for r in false_alarms]
    else:
        lines.append("没有误报。")

    lines += ["", "## 返工", ""]
    if reworked:
        ok = [r for r in reworked if r["rework_passed"]]
        lines.append(
            f"可返工的任务类（T1、T2、T3）中检出了 {len(reworked)} 个错误，自动返工后验证通过 {len(ok)} 个。"
        )
        still = [r for r in reworked if not r["rework_passed"]]
        if still:
            lines += ["", "返工后仍不通过的："] + [
                f"- {r['id']} {r['fault_description']}：{r.get('rework_summary', '')[:100]}" for r in still
            ]
        lines += ["", "T4 和 T5 是不可撤回的动作，检出错误后不自动重做，只如实告知用户。"]
    else:
        lines.append("没有需要返工的案例。")

    exec_times = [r["exec_seconds"] for r in valid]
    verify_times = [r["verify_seconds"] for r in valid]
    lines += [
        "",
        "## 耗时",
        "",
        f"- 执行：中位数 {statistics.median(exec_times):.1f} 秒，最长 {max(exec_times):.1f} 秒",
        f"- 验证：中位数 {statistics.median(verify_times):.2f} 秒，最长 {max(verify_times):.2f} 秒",
    ]

    if pauses:
        lines += ["", "## 本机暂停的响应时间", "", "从按下暂停到执行端确认停下。暂停在步骤边界生效。", ""]
        lines += [
            "| 条件 | 有效次数 | 中位数 | 最长 | 在步骤边界停下 | 最后一步做完才停 | 未计入 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for condition in ("正常", "慢网站"):
            group = [p for p in pauses if p["condition"] == condition]
            timed = [p for p in group if "latency_seconds" in p]
            if timed:
                values = [p["latency_seconds"] for p in timed]
                boundary = sum(1 for p in timed if p["outcome"] == "在步骤边界停下")
                lines.append(
                    f"| {condition} | {len(timed)} | {statistics.median(values):.2f} 秒 | {max(values):.2f} 秒 "
                    f"| {boundary} | {len(timed) - boundary} | {len(group) - len(timed)} |"
                )
            else:
                lines.append(f"| {condition} | 0 | — | — | — | — | {len(group)} |")
        lines += [
            "",
            "慢网站条件下每个页面人为延迟 2 秒。暂停只在步骤边界生效，所以响应时间取决于"
            "当前这一步还要多久做完；如果按下时已经是最后一步，这个动作会做完，之后的动作不再执行。"
            "未计入的是按下暂停时动作已经结束的情况。",
        ]

    if errors or not_applied:
        lines += ["", "## 无效案例", ""]
        lines += [f"- {r['id']} 运行出错：{r['error']}" for r in errors]
        lines += [f"- {r['id']} 的错误没有注入成功，不计入统计" for r in not_applied]

    lines += ["", "## 运行环境", ""]
    lines += [f"- {key}：{value}" for key, value in meta["environment"].items()]
    return "\n".join(lines) + "\n"


def environment() -> dict[str, str]:
    info = {"系统": platform.platform(), "Python": platform.python_version()}
    for package in ("mcp", "playwright", "openpyxl", "python-docx", "pypdf", "pywin32"):
        try:
            info[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            info[package] = "未安装"
    return info


async def main_async(args: argparse.Namespace) -> int:
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    out = ROOT / "experiments" / "results" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    selected = case_module.build()
    if args.family:
        selected = [c for c in selected if c["family"] in args.family]
    if args.limit:
        selected = selected[: args.limit]
    (out / "cases.json").write_text(json.dumps(selected, ensure_ascii=False, indent=1), encoding="utf-8")

    stack = Stack(ROOT / ".state" / "experiment", base_port=8921)
    stack.start()
    records: list[dict[str, Any]] = []
    pauses: list[dict[str, Any]] = []
    try:
        async with stack.agent() as agent:
            with (out / "results.jsonl").open("w", encoding="utf-8") as handle:
                for case in selected:
                    record = await run_case(agent, stack, case)
                    records.append(record)
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                    handle.flush()
                    mark = "出错" if "error" in record else ("通过" if record["verify_passed"] else "不通过")
                    print(f"{record['id']} {record['family']} {record['fault'] or '无错误':<28} 验证{mark}", flush=True)
            if args.pause_trials:
                pauses = await pause_trials(agent, stack, args.pause_trials, args.seed)
                (out / "pause.jsonl").write_text(
                    "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in pauses), encoding="utf-8"
                )
    finally:
        stack.stop()
        for name in ("executor.log", "executor.log.jsonl", "cloud.log", "mocks.log"):
            source = stack.state / name
            if source.exists():
                shutil.copy2(source, out / name)

    meta = {"started": started, "seed": args.seed, "environment": environment()}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = summarize(records, pauses, meta)
    (out / "summary.md").write_text(summary, encoding="utf-8")
    print(f"\n结果已写入 {out}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="听行对照实验")
    parser.add_argument("--family", nargs="*", help="只运行指定任务类，如 T1 T2")
    parser.add_argument("--limit", type=int, help="只运行前 N 个案例")
    parser.add_argument("--pause-trials", type=int, default=20, help="暂停响应的测量次数，0 为不测")
    parser.add_argument("--seed", type=int, default=20261129)
    sys.exit(asyncio.run(main_async(parser.parse_args())))


if __name__ == "__main__":
    main()
