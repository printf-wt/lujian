"""扮演智能体的 MCP 客户端连接。

密钥放在请求头 X-API-Key 里，不放在网址里：访问日志会记录完整的网址，
放在网址里的密钥会被写进日志。
"""

from __future__ import annotations

from mcp.client import Client
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client


def connect(base_url: str, api_key: str) -> Client:
    """返回一个尚未进入的客户端，用法：async with connect(url, key) as client。"""
    http = create_mcp_http_client(headers={"X-API-Key": api_key})
    return Client(streamable_http_client(f"{base_url.rstrip('/')}/mcp", http_client=http))
