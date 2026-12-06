"""Windows 本地执行端。

主动连接云端队列取作业、执行、回传结果。单台设备上的动作串行执行。
每个动作开始前和每个步骤边界都核对任务版本，过期动作直接停止。

启动：uv run python -m tinghang.local.executor
"""

from __future__ import annotations

import json
import time
import traceback
from typing import Any

import httpx

from tinghang import config
from tinghang.local import control, journal, skills
from tinghang.verify import snapshot, verifier

LOG_FILE = config.state_dir() / "executor.log.jsonl"


def log(event: str, job: dict[str, Any] | None = None, **extra: Any) -> None:
    record: dict[str, Any] = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "ts": round(time.time(), 3),
        "event": event,
    }
    if job:
        record.update(
            task_id=job["task_id"],
            task_version=job["task_version"],
            action_id=job["action_id"],
            job_id=job["job_id"],
            name=job["name"],
        )
    record.update(extra)
    line = json.dumps(record, ensure_ascii=False)
    with LOG_FILE.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    print(line, flush=True)


class Executor:
    def __init__(self) -> None:
        self.client = httpx.Client(
            base_url=config.CLOUD_URL,
            headers={"X-API-Key": config.require("TINGHANG_DEVICE_KEY")},
            timeout=40,
            trust_env=False,
        )

    def _checkpoint(self, job: dict[str, Any]) -> None:
        # 先看本机的暂停标记：不经过网络，用户按下暂停键后在下一个步骤边界立刻生效。
        if control.is_paused_locally(job["task_id"], job["task_version"]):
            raise skills.Aborted([])
        response = self.client.get(f"/device/task/{job['task_id']}")
        response.raise_for_status()
        state = response.json()
        if state["paused"] or state["version"] != job["task_version"]:
            raise skills.Aborted([])

    def _run(self, job: dict[str, Any]) -> skills.Outcome:
        ctx = skills.Context(
            task_id=job["task_id"],
            task_version=job["task_version"],
            job_id=job["job_id"],
            checkpoint=lambda: self._checkpoint(job),
            # 不可逆动作的第二阶段：用户已在本地确认，带回当时的预览。
            confirmed=(
                job["result"]
                if job["result"] and job["result"].get("decision") == "approved"
                else None
            ),
        )
        ctx.checkpoint()
        evidence_dir = skills.task_evidence_dir(job["task_id"])
        # 动手之前先由验证一侧记录状态快照，作为事后比对的基准。
        if not snapshot.exists(evidence_dir, "initial"):
            snapshot.take(config.roots(), evidence_dir, "initial")
        if job["name"] == "files_archive" and not snapshot.exists(evidence_dir, "archive"):
            snapshot.take(config.roots(), evidence_dir, "archive")

        journal.set_current(job["action_id"], job["name"])

        if job["kind"] == "undo":
            only = job["params"].get("skill")
            report = journal.undo(job["task_id"], only)
            if only in (None, "files_archive"):
                # 归档已撤销，下次归档前重新记录快照。
                (evidence_dir / "snapshot_archive.json").unlink(missing_ok=True)
            if report["problems"]:
                report["message"] = "部分改动未能撤销：" + "；".join(report["problems"])
                return skills.Outcome(skills.NEEDS_REVIEW, report, [])
            report["message"] = (
                f"已撤销 {len(report['restored'])} 处改动。" if report["restored"] else "没有需要撤销的改动。"
            )
            return skills.Outcome(skills.DONE, report, [])
        if job["kind"] == "verify":
            try:
                report = verifier.verify(
                    job["params"]["contract"],
                    roots=config.roots(),
                    evidence_dir=evidence_dir,
                    services=config.services(),
                )
            except verifier.ContractError as exc:
                return skills.Outcome(skills.FAILED, {"message": f"契约无效：{exc}"}, [])
            evidence = {
                "evidence_id": f"{job['task_id']}:verification:{job['job_id']}",
                "kind": "verification",
                "item": None,
                "data": report,
            }
            return skills.Outcome(skills.DONE, report, [evidence])
        skill = skills.SKILLS.get(job["name"])
        if skill is None:
            return skills.Outcome(skills.FAILED, {"message": f"未知技能 {job['name']}"}, [])
        return skill(ctx, job["params"])

    def handle(self, job: dict[str, Any]) -> None:
        log("start", job)
        started = time.monotonic()
        control.current_file().write_text(
            json.dumps(
                {k: job[k] for k in ("job_id", "task_id", "task_version", "action_id", "name")},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        try:
            outcome = self._run(job)
        except skills.Aborted as exc:
            outcome = skills.Outcome(
                "cancelled",
                {
                    "message": "动作已停止：任务被暂停或目标已变更。",
                    "completed_steps": exc.completed_steps,
                },
                [],
            )
        except Exception as exc:
            traceback.print_exc()
            outcome = skills.Outcome(
                skills.FAILED, {"message": f"执行出错：{type(exc).__name__}: {exc}"}, []
            )
        finally:
            control.current_file().unlink(missing_ok=True)
        seconds = round(time.monotonic() - started, 2)
        outcome.result["seconds"] = seconds
        self.client.post(
            "/device/report",
            json={
                "job_id": job["job_id"],
                "status": outcome.status,
                "result": outcome.result,
                "evidence": outcome.evidence,
            },
        ).raise_for_status()
        log(
            "finish",
            job,
            status=outcome.status,
            seconds=seconds,
            message=outcome.result.get("message") or outcome.result.get("summary") or "",
        )

    def run_forever(self) -> None:
        log("online", device_id=config.DEVICE_ID, cloud=config.CLOUD_URL)
        backoff = 1.0
        while True:
            try:
                response = self.client.post(
                    "/device/poll", json={"device_id": config.DEVICE_ID, "wait": 15}
                )
                response.raise_for_status()
                backoff = 1.0
            except httpx.HTTPError as exc:
                log("poll_error", error=f"{type(exc).__name__}: {exc}")
                time.sleep(backoff)
                backoff = min(backoff * 2, 30)
                continue
            job = response.json().get("job")
            if job:
                self.handle(job)


def main() -> None:
    try:
        Executor().run_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
