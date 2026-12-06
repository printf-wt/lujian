# 在 AgentArts 中接入听行 MCP 服务

前提：云端服务已部署到公网可访问的地址。AgentArts 无法访问本机或内网地址。

接入前先在本机确认链路是通的：启动本地执行端（`uv run python -m tinghang.local.executor`），再运行 `uv run python scripts/check_cloud_link.py`，看到"本机应答"即可。

密钥在项目根目录的 `.env` 文件里，`TINGHANG_API_KEY=` 后面的那一串。用记事本打开复制，不要发到聊天或群里。

1. 登录 AgentArts，左侧进入"我的资产 > MCP"。
2. 点击"创建 MCP > 空白创建"。
3. 按下表填写。

| 字段 | 填写内容 |
| --- | --- |
| 服务名称 | 听行本地执行 |
| 服务描述 | 把任务级技能下发到用户电脑执行，并提供独立验证和证据查询 |
| 类型 | HTTP，Streamable HTTP |
| 连接地址 | `http://<服务器公网IP>:8710/mcp`（华为云服务器，西南-贵阳一，12 月 5 日部署） |
| 鉴权方式 | API Key |
| 密钥位置 | Header |
| 参数名称 | `X-API-Key` |
| 参数值 | `.env` 中 `TINGHANG_API_KEY` 的值 |

4. 点击"安装"，在 MCP 列表中确认状态正常，应能看到七个工具：`skill_run`、`job_status`、`task_pause`、`task_resume`、`artifact_verify`、`task_undo`、`evidence_get`。
5. 在主智能体应用的技能中添加这个 MCP 服务。
6. 调试时先让智能体调用 `skill_run`，技能填 `ping`。本地执行端在线时会返回电脑名称，这就是云到端链路的验证结果。
