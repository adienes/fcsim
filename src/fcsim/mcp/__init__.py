"""A minimal Model Context Protocol server over HTTP, standard library only."""

from .connection import McpConnection
from .http import McpServer

__all__ = ["McpConnection", "McpServer"]
