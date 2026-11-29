"""Compatibility shim for proxy environment variables.

OpenSandbox（server 与 SDK）底层用 httpx 发请求。httpx 无法解析
NO_PROXY/no_proxy 中带方括号的 IPv6 条目（如 ``[::1]``），会在构造
HTTP 客户端时抛出 ``InvalidURL: Invalid port: ':1]'``。部分代理工具
（Clash Verge 等）恰好会写入这种格式。

在导入业务代码之前调用 :func:`sanitize_proxy_env`，把 ``[::1]`` 规范化为
``::1``，即可避免整个进程在启动/建沙箱时崩溃；无代理变量时是空操作。
"""

from __future__ import annotations

import os


def sanitize_proxy_env() -> None:
    for name in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(name)
        if raw is None or "[" not in raw:
            continue
        entries = []
        for part in raw.split(","):
            part = part.strip()
            if part.startswith("[") and part.endswith("]"):
                # httpx 不能解析带方括号的 IPv6 字面量，去掉方括号即可。
                part = part[1:-1]
            if part:
                entries.append(part)
        if entries:
            os.environ[name] = ",".join(entries)
        else:
            del os.environ[name]
