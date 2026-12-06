"""在一个进程里启动全部模拟网站：账单、邮箱、活动报名。

启动：uv run python -m tinghang.mock_all
"""

from __future__ import annotations

import asyncio

import uvicorn

from tinghang import config
from tinghang.mock_bills.site import app as bills_app
from tinghang.mock_forms.site import app as forms_app
from tinghang.mock_mail.site import app as mail_app

SITES = [
    ("账单网站", bills_app, config.MOCK_BILLS_PORT),
    ("模拟邮箱", mail_app, config.MOCK_MAIL_PORT),
    ("活动报名", forms_app, config.MOCK_FORMS_PORT),
]


async def serve() -> None:
    servers = []
    for name, app, port in SITES:
        print(f"{name}：http://127.0.0.1:{port}", flush=True)
        servers.append(
            uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        )
    await asyncio.gather(*(server.serve() for server in servers))


def main() -> None:
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
