"""Vectorworks 2026 Python 3.9.2 runtime package for vectorworks-mcp.

Strictly stdlib-only and Python 3.9.2 compatible. Executed inside Vectorworks'
embedded Python interpreter via IPythonScriptEngine by VectorworksMCP.vwlibrary.
"""

VERSION = "3.11.0"

try:
    from .dispatcher import COMMANDS, dispatch, run_from_file, run_from_repository
except ImportError:
    from dispatcher import COMMANDS, dispatch, run_from_file, run_from_repository

__all__ = ["VERSION", "COMMANDS", "dispatch", "run_from_file", "run_from_repository"]
