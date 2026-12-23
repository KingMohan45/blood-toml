# blood-toml

Fast TOML 1.1/1.0 parser, validator, and comment-preserving editor/formatter for Python, powered by [Blood](https://github.com/anomalyco/blood) (`pkg/toml` v0.1.0, Blood v0.0.19).

- **TOML 1.1 by default** with strict TOML 1.0 gating via `spec="1.0"`.
- **Zero-copy input views** for `bytes`, `bytearray`, `memoryview`, and `str`.
- **100% comment-preserving** single-value edits (`set_value`) and formatting (`format`).
- **Thread-safe C shim** using per-thread `pthread_key_t` state with lazy `blood_thread_enter()` / `blood_thread_leave()` cleanup; GIL-safe ASCII key cache (disabled under `Py_GIL_DISABLED`).
- **Portable `-O3` wheel** (`974 KB` `.so`, `424 KB` compressed inside the macOS arm64 wheel; no `-march=native`).

## Benchmarks

Measured against the installed portable `-O3` wheel (`blood_toml-0.1.0-cp312-cp312-macosx_15_0_arm64.whl`) on macOS arm64, CPython 3.12.13, median of 7 trials (5 on 1 MB; 3 for `tomlkit` on 1 MB). Full tables and native Blood ceiling numbers live in [BENCHMARK.md](BENCHMARK.md).

| Operation | `blood-toml` | vs `rtoml` (Rust) | vs `tomllib` (stdlib) | vs `tomlkit` |
|---|---:|---:|---:|---:|
| `loads(bytes)` | 172 - 404 MB/s | **2.13x - 2.80x faster** | **18.3x - 28.9x faster** | **150.5x - 293.7x faster** |
| `check(bytes)` (validate only) | 680 - 1,252 MB/s | **7.2x - 9.9x faster** (`loads`) | **68.7x - 89.6x faster** (`loads`) | - |
| `set_value` (comment-preserving) | 417 - 1,033 MB/s | - | - | **580.5x - 956.1x faster** |
| `format` (comment-preserving) | 154 - 303 MB/s | **2.6x - 4.5x faster** (non-CP round-trip) | - | **128.5x - 345.2x faster** |

## Install

```bash
pip install blood-toml
```

Building from source requires:
- Python 3.10+ (tested on CPython 3.12 and 3.14)
- Clang 16+
- Blood `v0.0.19` (`$BLOOD_BIN`, `blood` on `PATH`, or `~/.blood/bin/blood`)

On Linux arm64/x86_64 release builds, set `BLOOD_CPU=generic` for portable CPU targets.

## Quickstart

```python
import blood_toml

data = blood_toml.loads(b'[package]\nname = "demo"\nversion = "0.1.0"\n')
assert blood_toml.check(b'title = "ok"\n') is True

with open("pyproject.toml", "rb") as fp:
    cfg = blood_toml.load(fp)

# Strict TOML 1.0 mode (default is 1.1)
data_v10 = blood_toml.loads(b"a = 1\n", spec="1.0")

# Comment-preserving edit (upserts missing keys) and formatting
src = '[package]\nversion = "0.1.0"  # bump me\n'
updated = blood_toml.set_value(src, "package.version", '"0.2.0"')
formatted = blood_toml.format(updated, indent=2, sort_keys=False)
```

## API Reference

- `loads(data: bytes | bytearray | memoryview | str, *, spec: str = "1.1") -> dict[str, Any]`
  Parse TOML into nested Python `dict`/`list`/scalar/`datetime` objects.
- `load(fp: IO[bytes] | IO[str], *, spec: str = "1.1") -> dict[str, Any]`
  Read and parse TOML from a binary or text file-like object.
- `check(data: bytes | bytearray | memoryview | str, *, spec: str = "1.1") -> bool`
  Validate TOML without constructing Python objects.
- `set_value(src: bytes | bytearray | memoryview | str, path: str, value_toml: str, *, spec: str = "1.1") -> str`
  Perform a comment-preserving splice edit at a dotted key path (inserts missing keys; raises `TOMLDecodeError` on syntax errors or traversal conflicts).
- `format(src: bytes | bytearray | memoryview | str, *, indent: int = 2, sort_keys: bool = False, spec: str = "1.1") -> str`
  Format TOML while preserving comments.
- `TOMLDecodeError(ValueError)`
  Raised on parse errors and edit conflicts (`ValueError` subclass matching `tomllib.TOMLDecodeError`).
- `__version__` (`"0.1.0"`)

## Reproducing Benchmarks

```bash
python bench/gen_corpora.py
# Place real-world Cargo.toml / pyproject.toml fixtures in bench/data/ if desired.
python bench/run_bench.py
```

## Limitations / Pre-alpha Notice

This package embeds Blood `v0.0.19` (`pkg/toml` `0.1.0`), which is pre-alpha software with no backwards-compatibility guarantees before `1.0`. The Blood layer contains zero `unsafe` code, and Blood's unaudited crypto and TLS packages are not imported or linked.

- `dumps()` (Python `dict` -> TOML serialization) is not yet implemented.
- `set_value` re-validates the full document per call; batched multi-op edits are planned.
- Free-threaded CPython builds (`3.13t`/`3.14t`) disable the ASCII key cache for thread safety; standard GIL builds retain full cache speed.

## License

MIT License. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
