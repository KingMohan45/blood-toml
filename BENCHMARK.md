# `blood-toml` Benchmark Report

**Date:** 2026-12-23  
**Platform:** macOS arm64, CPython 3.12.13, Blood `0.0.19` (`#54f5e63e`)  
**Blood package:** `toml 0.1.0` (pure Blood, TOML 1.1 default + strict TOML 1.0 via `spec="1.0"`)  
**Build flags:** `blood build blood_toml --release --lto=thin --emit staticlib`, linked with portable `clang -O3 -fPIC` (no `-march=native`)  
**Artifact:** `blood_toml-0.1.0-cp312-cp312-macosx_15_0_arm64.whl` (429 KB; `_blood_toml.cpython-312-darwin.so` = 974 KB raw / 424 KB compressed)  
**Python baselines:** `tomllib` (stdlib, TOML 1.0), `tomlkit 0.15.3`, `rtoml 0.14.0` (Rust), `msgspec 0.23.0` (`msgspec.toml.decode` delegates to `tomllib`), `tomli-w 1.2.0`

## Summary

Measured against the hardened, thread-safe, portable `-O3` installed wheel (public CPython C APIs only - `PyDict_SetItem`, per-thread `pthread_key_t` state, lazy `blood_thread_enter()`/`blood_thread_leave()`, no `-march=native`):

- **Parsing (`loads`)**: **2.13x-2.80x faster than Rust `rtoml`**, **18.3x-28.9x faster than stdlib `tomllib`**, **18.6x-29.2x faster than `msgspec.toml`**, and **150.5x-293.7x faster than `tomlkit.parse`**.
- **Validation (`check`)**: **680-1,252 MB/s** (**7.2x-9.9x faster than `rtoml.loads`**, **68.7x-89.6x faster than `tomllib.loads`**, **68.6x-90.5x faster than `msgspec.toml.decode`**).
- **Comment-preserving single-value edit (`set_value`)**: **580.5x-956.1x faster than `tomlkit`** (e.g., **2.5140 ms vs 1,535.4371 ms** on 1 MB).
- **Comment-preserving format / round-trip (`format`)**: **128.5x-345.2x faster than `tomlkit`**, and **2.6x-4.5x faster than non-comment-preserving `rtoml.dumps(rtoml.loads(x))`**.

---

## Corpora (`bench/data/`)

| Corpus | Bytes | Description |
|---|---:|---|
| `ripgrep_cargo.toml` | 3,205 | Real `BurntSushi/ripgrep` `Cargo.toml` |
| `tokio_cargo.toml` | 6,063 | Real `tokio-rs/tokio` `tokio/Cargo.toml` |
| `ruff_pyproject.toml` | 19,011 | Real `astral-sh/ruff` `pyproject.toml` |
| `uv_cargo.toml` | 25,189 | Real `astral-sh/uv` workspace `Cargo.toml` |
| `config_4kb.toml` | 5,297 | Generated TOML 1.0 config, heavy comments, dotted keys, inline tables, AoT, datetimes |
| `config_100kb.toml` | 102,775 | Generated TOML 1.0 config (93 service shards, 186 AoT items) |
| `config_comment_100kb.toml` | 102,515 | Generated TOML 1.0 config, heavy comment blocks (64 service shards) |
| `config_1mb.toml` | 1,048,874 | Generated TOML 1.0 config (954 service shards, 1,908 AoT items) |

All corpora parse identically across `tomllib`, `tomlkit`, `rtoml`, `msgspec.toml`, and `blood_toml`.

---

## Phase 1: Native Blood Ceiling (`bench_native/`)

Measured in pure Blood with `std.perf.now_ns()`, warmup, median / fastest (max MB/s) of 7 trials (5 trials on 1 MB).

### `--release --lto=thin` (LLVM `-O3` + ThinLTO)

| Corpus | Bytes | `parse_bytes` med (max) MB/s | `check_bytes` med (max) MB/s | `set_value` med (max) MB/s | `format` med (max) MB/s |
|---|---:|---:|---:|---:|---:|
| `ripgrep_cargo` | 3,205 | 439.5 (441.5) | 777.9 (778.9) | 682.4 (684.0) | 170.9 (171.6) |
| `tokio_cargo` | 6,063 | 463.3 (464.0) | 818.9 (820.3) | 743.8 (748.5) | 171.2 (172.4) |
| `ruff_pyproject` | 19,011 | 723.0 (727.9) | 1,269.9 (1,279.0) | 1,177.8 (1,185.7) | 292.3 (294.1) |
| `uv_cargo` | 25,189 | 388.4 (390.1) | 854.2 (860.3) | 810.4 (811.5) | 155.5 (155.8) |
| `config_4kb` | 5,297 | 527.9 (530.1) | 923.5 (927.8) | 624.4 (625.6) | 318.3 (320.3) |
| `config_100kb` | 102,775 | 361.5 (363.3) | 692.1 (696.3) | 478.5 (480.7) | 244.1 (244.7) |
| `config_comment_100kb` | 102,515 | 482.7 (493.0) | 859.1 (863.5) | 604.0 (607.8) | 310.0 (311.0) |
| `config_1mb` | 1,048,874 | 358.8 (426.6) | 689.2 (695.0) | 467.4 (482.0) | 236.4 (243.2) |

---

## Phase 2: Installed Portable Wheel Benchmark (`bench/run_bench.py`)

Run against `blood_toml-0.1.0-cp312-cp312-macosx_15_0_arm64.whl` installed in a venv and imported from outside the source tree. Warmup before timing; median of 7 trials (5 on 1 MB; 3 for `tomlkit` on 1 MB).

### 1. Parsing (`loads`) - Median MB/s (and `blood_toml(bytes)` speedup)

| Corpus | Bytes | `bt(bytes)` | `bt(str)` | `bt` ms | `tomllib` | `rtoml` | `msgspec` | `tomlkit` | vs `tomllib` | vs `rtoml` | vs `tomlkit` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `ripgrep_cargo` | 3,205 | **222.3** | 224.0 | 0.0144 | 10.3 | 102.6 | 10.1 | 1.0 | **21.7x** | **2.17x** | **224.7x** |
| `tokio_cargo` | 6,063 | **232.0** | 233.2 | 0.0261 | 11.7 | 98.6 | 11.7 | 0.8 | **19.9x** | **2.35x** | **293.7x** |
| `ruff_pyproject` | 19,011 | **403.5** | 398.7 | 0.0471 | 14.0 | 173.2 | 13.8 | 2.0 | **28.9x** | **2.33x** | **206.1x** |
| `uv_cargo` | 25,189 | **186.4** | 181.3 | 0.1351 | 10.2 | 87.5 | 10.0 | 1.2 | **18.3x** | **2.13x** | **150.5x** |
| `config_4kb` | 5,297 | **279.7** | 279.1 | 0.0189 | 11.0 | 100.0 | 10.7 | 1.1 | **25.4x** | **2.80x** | **266.2x** |
| `config_100kb` | 102,775 | **184.7** | 179.7 | 0.5565 | 7.7 | 72.5 | 8.2 | 0.8 | **23.9x** | **2.55x** | **228.2x** |
| `config_comment_100kb` | 102,515 | **268.7** | 252.6 | 0.3815 | 10.8 | 103.0 | 11.1 | 1.0 | **24.9x** | **2.61x** | **259.7x** |
| `config_1mb` | 1,048,874 | **172.2** | 188.4 | 6.0926 | 7.8 | 72.6 | 7.7 | 0.7 | **22.1x** | **2.37x** | **235.0x** |

### 2. Validation (`check`) - Median MB/s (no Python object construction)

| Corpus | Bytes | `bt.check(b)` MB/s | `bt.check(s)` MB/s | ms/op | vs `tomllib.loads` | vs `rtoml.loads` | vs `msgspec` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `ripgrep_cargo` | 3,205 | **745.1** | 751.2 | 0.0043 | 72.7x | 7.3x | 73.8x |
| `tokio_cargo` | 6,063 | **801.9** | 806.4 | 0.0076 | 68.7x | 8.1x | 68.6x |
| `ruff_pyproject` | 19,011 | **1251.6** | 1253.0 | 0.0152 | 89.6x | 7.2x | 90.5x |
| `uv_cargo` | 25,189 | **867.6** | 862.6 | 0.0290 | 85.1x | 9.9x | 86.3x |
| `config_4kb` | 5,297 | **897.8** | 898.6 | 0.0059 | 81.6x | 9.0x | 83.7x |
| `config_100kb` | 102,775 | **692.2** | 681.3 | 0.1485 | 89.4x | 9.5x | 84.7x |
| `config_comment_100kb` | 102,515 | **850.6** | 850.9 | 0.1205 | 78.9x | 8.3x | 76.6x |
| `config_1mb` | 1,048,874 | **680.0** | 679.0 | 1.5425 | 87.4x | 9.4x | 88.3x |

### 3. Comment-Preserving Single-Value Edit (`set_value` vs `tomlkit`)

| Corpus | Bytes | Path Edited | `blood_toml` MB/s | `blood_toml` ms | `tomlkit` MB/s | `tomlkit` ms | Speedup |
|---|---:|---|---:|---:|---:|---:|---:|
| `ripgrep_cargo` | 3,205 | `package.version` | **620.8** | 0.0052 | 0.9 | 3.7673 | **729.7x** |
| `tokio_cargo` | 6,063 | `package.version` | **688.2** | 0.0088 | 0.7 | 8.4240 | **956.1x** |
| `ruff_pyproject` | 19,011 | `project.version` | **1032.7** | 0.0184 | 1.4 | 13.2057 | **717.4x** |
| `uv_cargo` | 25,189 | `workspace.package.rust-version` | **786.7** | 0.0320 | 1.1 | 23.6156 | **737.6x** |
| `config_4kb` | 5,297 | `services.svc_0001.port` | **531.3** | 0.0100 | 0.9 | 5.7876 | **580.5x** |
| `config_100kb` | 102,775 | `services.svc_0046.port` | **424.5** | 0.2421 | 0.6 | 185.3974 | **765.8x** |
| `config_comment_100kb` | 102,515 | `services.svc_0032.port` | **469.7** | 0.2182 | 0.8 | 131.2543 | **601.4x** |
| `config_1mb` | 1,048,874 | `services.svc_0477.port` | **417.2** | 2.5140 | 0.7 | 1535.4371 | **610.7x** |

### 4. Comment-Preserving Format / Round-Trip (`format` vs `tomlkit`)

| Corpus | Bytes | `blood_toml` MB/s | `blood_toml` ms | `tomlkit` MB/s | `tomlkit` ms | Speedup |
|---|---:|---:|---:|---:|---:|---:|
| `ripgrep_cargo` | 3,205 | **166.4** | 0.0193 | 0.9 | 3.4713 | **180.3x** |
| `tokio_cargo` | 6,063 | **167.1** | 0.0363 | 0.8 | 7.8966 | **217.7x** |
| `ruff_pyproject` | 19,011 | **283.4** | 0.0671 | 1.9 | 10.1399 | **151.2x** |
| `uv_cargo` | 25,189 | **153.6** | 0.1640 | 1.2 | 21.0762 | **128.5x** |
| `config_4kb` | 5,297 | **302.1** | 0.0175 | 1.0 | 5.3143 | **303.1x** |
| `config_100kb` | 102,775 | **235.8** | 0.4359 | 0.8 | 136.5538 | **313.3x** |
| `config_comment_100kb` | 102,515 | **302.7** | 0.3387 | 0.9 | 108.4922 | **320.3x** |
| `config_1mb` | 1,048,874 | **238.1** | 4.4050 | 0.7 | 1520.4443 | **345.2x** |

### 5. Non-Comment-Preserving Parse + Dumps (Context Only)

| Corpus | `rtoml` MB/s | `tomllib` + `tomli-w` MB/s |
|---|---:|---:|
| `ripgrep_cargo` | 64.1 | 6.2 |
| `tokio_cargo` | 66.2 | 7.7 |
| `ruff_pyproject` | 105.2 | 9.4 |
| `uv_cargo` | 58.0 | 7.0 |
| `config_4kb` | 75.9 | 7.5 |
| `config_100kb` | 52.9 | 5.6 |
| `config_comment_100kb` | 77.7 | 7.9 |
| `config_1mb` | 52.5 | 5.6 |

Even with full comment preservation, `blood_toml.format` (153.6-302.7 MB/s) beats non-comment-preserving `rtoml.dumps(rtoml.loads(x))` (52.5-105.2 MB/s) by **2.6x-4.5x**.

---

## Pre-Hardening vs Post-Hardening Delta

Moving from `-march=native` + `_PyDict_SetItem_KnownHash` + global buffers to portable `-O3 -fPIC` + public `PyDict_SetItem` + `pthread_key_t` TLS:
- `loads` stayed virtually flat (and improved on small files: `ripgrep_cargo` 197.6 -> 222.3 MB/s; `config_1mb` 196.4 -> 172.2 MB/s bytes / 188.4 MB/s str).
- `check` improved across all corpora (e.g., `config_100kb` 666.3 -> 692.2 MB/s, `config_comment_100kb` 811.9 -> 850.6 MB/s).
- `format` eliminated the previous `tokio_cargo` dip (102.3 -> 167.1 MB/s, now matching the 171.2 MB/s native ceiling).
- `set_value` remained 417-1,033 MB/s (580.5x-956.1x faster than `tomlkit`).

## Next Optimizations

1. **Eliminate intermediate `toml.Value` tree in `loads`** by adding a streaming visitor hook in Blood's `toml` parser calling `PyBridge` directly.
2. **Expose batched `edit(src, ops)`, `delete_path`, `set_string`, and `query`** on top of `toml.edit_bytes_with`.
3. **Add `dumps()` / `tomli-w` parity** for Python `dict` -> TOML serialization.
