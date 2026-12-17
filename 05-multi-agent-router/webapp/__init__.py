"""05 多用户平台前端（webapp）。

零依赖：标准库 HTTP 服务 + 原生 HTML/CSS/JS。
"""
from .platform import Platform, PlatformError

__all__ = ["Platform", "PlatformError"]
