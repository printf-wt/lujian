"""版式规范。规范是契约的一部分，以数据文件形式存放，技能和验证器各自读取。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_FILE = Path(__file__).with_name("formats.json")


def load_formats() -> dict[str, dict[str, Any]]:
    return json.loads(_FILE.read_text(encoding="utf-8"))


def load_contacts() -> dict[str, dict[str, str]]:
    """通讯录（演示用，地址均为虚构）。"""
    return json.loads(_FILE.with_name("contacts.json").read_text(encoding="utf-8"))
