from typing import IO, Any, Literal

__version__: str
__all__: list[str]

TomlSpec = Literal["1.0", "1.1"]

class TOMLDecodeError(ValueError): ...

def loads(
    data: bytes | bytearray | memoryview | str,
    *,
    spec: TomlSpec = "1.1",
) -> dict[str, Any]: ...

def load(
    fp: IO[bytes] | IO[str],
    *,
    spec: TomlSpec = "1.1",
) -> dict[str, Any]: ...

def check(
    data: bytes | bytearray | memoryview | str,
    *,
    spec: TomlSpec = "1.1",
) -> bool: ...

def set_value(
    src: bytes | bytearray | memoryview | str,
    path: str,
    value_toml: str,
    *,
    spec: TomlSpec = "1.1",
) -> str: ...

def format(
    src: bytes | bytearray | memoryview | str,
    *,
    indent: int = 2,
    sort_keys: bool = False,
    spec: TomlSpec = "1.1",
) -> str: ...
