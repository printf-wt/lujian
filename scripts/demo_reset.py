"""把演示环境重置到干净状态，供录制视频或现场演示前使用。

运行：uv run python scripts/demo_reset.py
      uv run python scripts/demo_reset.py --fault 燃气费 152.20    重置后再放一个一次性的错误注入
      uv run python scripts/demo_reset.py --fault-only 燃气费 152.20  只放错误注入，不重置

重置不删除任何文件，而是把它们挪到 .state/demo_backup/<时间>/ 下：
- 账单文件夹里的全部内容；
- 下载文件夹里以 ebill_ 开头的电子账单（其他文件不动）；
- 文档文件夹里的全部内容，然后重新生成两份样例：奖学金申请书、报名信息；
- 模拟邮箱和模拟报名网站的记录；
- 遗留的暂停标记和错误注入。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tinghang import config  # noqa: E402
from tinghang.samples import make_bad_application, make_registration_info  # noqa: E402


def move_all(paths: list[Path], target: Path) -> int:
    moved = 0
    for path in paths:
        target.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(target / path.name))
        moved += 1
    return moved


def reset() -> None:
    backup = config.state_dir() / "demo_backup" / time.strftime("%Y%m%d-%H%M%S")
    state = config.state_dir()

    bills = move_all(list(config.bills_dir().iterdir()), backup / "账单文件夹")
    ebills = move_all(list(config.downloads_dir().glob("ebill_*.pdf")), backup / "下载文件夹")
    docs = move_all(list(config.documents_dir().iterdir()), backup / "文档文件夹")
    records = move_all(
        [p for p in (state / "mock_mail.json", state / "mock_forms.json") if p.exists()],
        backup / "模拟网站记录",
    )
    leftovers = move_all(
        [*state.glob("pause_*.flag"), *[p for p in (state / "fault.json",) if p.exists()]],
        backup / "遗留标记",
    )

    make_bad_application(config.documents_dir() / "奖学金申请书.docx")
    make_registration_info(config.documents_dir() / "报名信息.docx")

    print(f"账单文件夹：挪走 {bills} 项，现在是空的")
    print(f"下载文件夹：挪走 {ebills} 份电子账单，其他文件没有动")
    print(f"文档文件夹：挪走 {docs} 项，已重新生成 奖学金申请书.docx 和 报名信息.docx")
    print(f"模拟邮箱和报名记录：挪走 {records} 个文件；遗留标记：{leftovers} 个")
    if bills or ebills or docs or records or leftovers:
        print(f"原有内容保存在：{backup}")


def place_fault(item: str, amount: str) -> None:
    path = config.state_dir() / "fault.json"
    path.write_text(
        json.dumps({"kind": "amount", "item": item, "amount": amount}, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"已放置一次性错误注入：下一次写表时，{item}会被写成 {amount} 元")


def main() -> None:
    parser = argparse.ArgumentParser(description="重置听行的演示环境")
    parser.add_argument("--fault", nargs=2, metavar=("项目", "金额"), help="重置后放置错误注入")
    parser.add_argument("--fault-only", nargs=2, metavar=("项目", "金额"), help="只放置错误注入")
    args = parser.parse_args()
    if args.fault_only:
        place_fault(*args.fault_only)
        return
    reset()
    if args.fault:
        place_fault(*args.fault)


if __name__ == "__main__":
    main()
