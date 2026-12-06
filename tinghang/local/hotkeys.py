"""Windows 全局快捷键（Ctrl+Alt+字母）。

用系统的 RegisterHotKey 注册，无论焦点在哪个窗口都能触发，不需要额外依赖。
同一个组合键只能被一个程序注册，所以每个功能给一组候选键，依次尝试，
用第一个注册成功的。调用方应把实际生效的键告诉用户。
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Callable

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312


def listen(bindings: list[tuple[list[str], Callable[[], None]]]) -> list[str | None]:
    """在后台线程里注册并监听快捷键。

    bindings 的每一项是 (候选键列表, 处理函数)。
    返回与 bindings 等长的列表：每个功能实际注册成功的键，全部失败则为 None。
    """
    chosen: list[str | None] = [None] * len(bindings)
    ready = threading.Event()

    def loop() -> None:
        user32 = ctypes.windll.user32
        handlers: dict[int, Callable[[], None]] = {}
        taken: set[str] = set()
        for index, (candidates, handler) in enumerate(bindings):
            for key in candidates:
                key = (key or "").strip().upper()
                if len(key) != 1 or key in taken:
                    continue
                hotkey_id = index + 1
                modifiers = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
                if user32.RegisterHotKey(None, hotkey_id, modifiers, ord(key)):
                    handlers[hotkey_id] = handler
                    chosen[index] = key
                    taken.add(key)
                    break
        ready.set()
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == WM_HOTKEY and message.wParam in handlers:
                # 处理函数可能要访问网络，放到别的线程，避免堵住按键消息。
                threading.Thread(target=handlers[message.wParam], daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    ready.wait(5)
    return chosen
