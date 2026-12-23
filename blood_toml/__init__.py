"""Fast TOML 1.1/1.0 parser, validator, and comment-preserving editor/formatter."""
from __future__ import annotations

from typing import IO, Any

from ._blood_toml import TOMLDecodeError, check, format, loads, set_value

__version__ = "0.1.0"

__all__ = [
    "TOMLDecodeError",
    "__version__",
    "check",
    "format",
    "load",
    "loads",
    "set_value",
]


def load(
    fp: IO[bytes] | IO[str],
    *,
    spec: str = "1.1",
) -> dict[str, Any]:
    """Read and parse TOML from a binary or text file-like object."""
    return loads(fp.read(), spec=spec)
