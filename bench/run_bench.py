"""Fair head-to-head benchmark comparing blood_toml vs tomllib, tomlkit, rtoml, msgspec.toml, and tomli-w."""
from __future__ import annotations

import json
import pathlib
import statistics
import sys
import time
import tomllib

import msgspec
import rtoml
import tomli_w
import tomlkit

DATA_DIR = pathlib.Path(__file__).resolve().parent / "data"

CORPORA = [
    ("ripgrep_cargo", "ripgrep_cargo.toml", ("package", "version"), '"16.0.1"', "16.0.1", 7, 30),
    ("tokio_cargo", "tokio_cargo.toml", ("package", "version"), '"1.55.1"', "1.55.1", 7, 20),
    ("ruff_pyproject", "ruff_pyproject.toml", ("project", "version"), '"0.17.9"', "0.17.9", 7, 15),
    ("uv_cargo", "uv_cargo.toml", ("workspace", "package", "rust-version"), '"1.99.0"', "1.99.0", 7, 15),
    ("config_4kb", "config_4kb.toml", ("services", "svc_0001", "port"), "9123", 9123, 7, 25),
    ("config_100kb", "config_100kb.toml", ("services", "svc_0046", "port"), "9123", 9123, 7, 3),
    ("config_comment_100kb", "config_comment_100kb.toml", ("services", "svc_0032", "port"), "9123", 9123, 7, 3),
    ("config_1mb", "config_1mb.toml", ("services", "svc_0477", "port"), "9123", 9123, 5, 1),
]


def bench_fn(fn, size: int, trials: int, iters: int) -> dict:
    # Warmup
    _ = fn()
    samples_ns = []
    for _ in range(trials):
        t0 = time.perf_counter_ns()
        for _ in range(iters):
            _ = fn()
        t1 = time.perf_counter_ns()
        samples_ns.append((t1 - t0) / iters)
    med_ns = statistics.median(samples_ns)
    min_ns = min(samples_ns)
    return {
        "med_ms": med_ns / 1e6,
        "min_ms": min_ns / 1e6,
        "med_mbs": (size * 1000.0) / med_ns if med_ns > 0 else float("inf"),
        "max_mbs": (size * 1000.0) / min_ns if min_ns > 0 else float("inf"),
    }


def tk_edit(src: str, keys: tuple[str, ...], py_val) -> str:
    doc = tomlkit.parse(src)
    cur = doc
    for k in keys[:-1]:
        cur = cur[k]
    cur[keys[-1]] = py_val
    return tomlkit.dumps(doc)


def main() -> None:
    import blood_toml

    results = {"parse": [], "check": [], "edit": [], "format": [], "non_cp_roundtrip": []}

    print("=== PARSE (loads) - Median MB/s (ms/op) ===")
    hdr = f"{'corpus':22s} {'size':>9s} | {'bt(b)':>10s} {'bt(s)':>10s} {'tomllib':>10s} {'rtoml':>10s} {'msgspec':>10s} {'tomlkit':>10s}"
    print(hdr)
    print("-" * len(hdr))
    for name, fname, keys, val_toml, py_val, trials, iters in CORPORA:
        raw = (DATA_DIR / fname).read_bytes()
        txt = raw.decode("utf-8")
        sz = len(raw)
        # Keep tomlkit trials bounded on 1MB (it's very slow!)
        tk_trials = 3 if sz > 500_000 else trials
        tk_iters = 1 if sz >= 100_000 else max(1, iters // 5)

        r_bt_b = bench_fn(lambda: blood_toml.loads(raw), sz, trials, iters)
        r_bt_s = bench_fn(lambda: blood_toml.loads(txt), sz, trials, iters)
        r_tl = bench_fn(lambda: tomllib.loads(txt), sz, trials, iters)
        r_rt = bench_fn(lambda: rtoml.loads(txt), sz, trials, iters)
        r_ms = bench_fn(lambda: msgspec.toml.decode(raw), sz, trials, iters)
        r_tk = bench_fn(lambda: tomlkit.parse(txt), sz, tk_trials, tk_iters)

        print(
            f"{name:22s} {sz:9,d} | "
            f"{r_bt_b['med_mbs']:10.1f} {r_bt_s['med_mbs']:10.1f} "
            f"{r_tl['med_mbs']:10.1f} {r_rt['med_mbs']:10.1f} "
            f"{r_ms['med_mbs']:10.1f} {r_tk['med_mbs']:10.1f}"
        )
        results["parse"].append({
            "corpus": name, "bytes": sz,
            "blood_toml_bytes": r_bt_b, "blood_toml_str": r_bt_s,
            "tomllib": r_tl, "rtoml": r_rt, "msgspec": r_ms, "tomlkit": r_tk,
        })

    print("\n=== CHECK (validate only) - Median MB/s (ms/op) ===")
    hdr = f"{'corpus':22s} {'size':>9s} | {'bt_chk(b)':>10s} {'bt_chk(s)':>10s} {'bt_chk ms':>10s} | {'vs tomllib':>10s} {'vs rtoml':>10s} {'vs msgspec':>10s}"
    print(hdr)
    print("-" * len(hdr))
    for i, (name, fname, keys, val_toml, py_val, trials, iters) in enumerate(CORPORA):
        raw = (DATA_DIR / fname).read_bytes()
        txt = raw.decode("utf-8")
        sz = len(raw)
        c_b = bench_fn(lambda: blood_toml.check(raw), sz, trials, iters)
        c_s = bench_fn(lambda: blood_toml.check(txt), sz, trials, iters)
        p_row = results["parse"][i]
        vs_tl = c_b["med_mbs"] / p_row["tomllib"]["med_mbs"]
        vs_rt = c_b["med_mbs"] / p_row["rtoml"]["med_mbs"]
        vs_ms = c_b["med_mbs"] / p_row["msgspec"]["med_mbs"]
        print(
            f"{name:22s} {sz:9,d} | "
            f"{c_b['med_mbs']:10.1f} {c_s['med_mbs']:10.1f} {c_b['med_ms']:10.4f} | "
            f"{vs_tl:9.1f}x {vs_rt:9.1f}x {vs_ms:9.1f}x"
        )
        results["check"].append({
            "corpus": name, "bytes": sz,
            "blood_toml_check_bytes": c_b, "blood_toml_check_str": c_s,
            "vs_tomllib": vs_tl, "vs_rtoml": vs_rt, "vs_msgspec": vs_ms,
        })

    print("\n=== COMMENT-PRESERVING EDIT (set_value) - Median MB/s & ms/op ===")
    hdr = f"{'corpus':22s} {'size':>9s} | {'bt MB/s':>9s} {'bt ms':>9s} | {'tk MB/s':>9s} {'tk ms':>10s} | {'speedup':>9s}"
    print(hdr)
    print("-" * len(hdr))
    for name, fname, keys, val_toml, py_val, trials, iters in CORPORA:
        txt = (DATA_DIR / fname).read_text(encoding="utf-8")
        sz = len(txt.encode("utf-8"))
        path = ".".join(keys)
        tk_trials = 3 if sz > 500_000 else trials
        tk_iters = 1 if sz >= 100_000 else max(1, iters // 5)

        e_bt = bench_fn(lambda: blood_toml.set_value(txt, path, val_toml), sz, trials, iters)
        e_tk = bench_fn(lambda: tk_edit(txt, keys, py_val), sz, tk_trials, tk_iters)
        sp = e_tk["med_ms"] / e_bt["med_ms"]
        print(
            f"{name:22s} {sz:9,d} | "
            f"{e_bt['med_mbs']:9.1f} {e_bt['med_ms']:9.4f} | "
            f"{e_tk['med_mbs']:9.1f} {e_tk['med_ms']:10.4f} | "
            f"{sp:8.1f}x"
        )
        results["edit"].append({
            "corpus": name, "bytes": sz, "path": path,
            "blood_toml": e_bt, "tomlkit": e_tk, "speedup": sp,
        })

    print("\n=== COMMENT-PRESERVING FORMAT / ROUND-TRIP - Median MB/s & ms/op ===")
    hdr = f"{'corpus':22s} {'size':>9s} | {'bt MB/s':>9s} {'bt ms':>9s} | {'tk MB/s':>9s} {'tk ms':>10s} | {'speedup':>9s}"
    print(hdr)
    print("-" * len(hdr))
    for name, fname, keys, val_toml, py_val, trials, iters in CORPORA:
        txt = (DATA_DIR / fname).read_text(encoding="utf-8")
        sz = len(txt.encode("utf-8"))
        tk_trials = 3 if sz > 500_000 else trials
        tk_iters = 1 if sz >= 100_000 else max(1, iters // 5)

        f_bt = bench_fn(lambda: blood_toml.format(txt), sz, trials, iters)
        f_tk = bench_fn(lambda: tomlkit.dumps(tomlkit.parse(txt)), sz, tk_trials, tk_iters)
        sp = f_tk["med_ms"] / f_bt["med_ms"]
        print(
            f"{name:22s} {sz:9,d} | "
            f"{f_bt['med_mbs']:9.1f} {f_bt['med_ms']:9.4f} | "
            f"{f_tk['med_mbs']:9.1f} {f_tk['med_ms']:10.4f} | "
            f"{sp:8.1f}x"
        )
        results["format"].append({
            "corpus": name, "bytes": sz,
            "blood_toml": f_bt, "tomlkit": f_tk, "speedup": sp,
        })

    print("\n=== NON-COMMENT-PRESERVING PARSE+DUMPS (context) - Median MB/s ===")
    for name, fname, keys, val_toml, py_val, trials, iters in CORPORA:
        txt = (DATA_DIR / fname).read_text(encoding="utf-8")
        sz = len(txt.encode("utf-8"))
        rt_rt = bench_fn(lambda: rtoml.dumps(rtoml.loads(txt)), sz, trials, max(1, iters // 2))
        tl_rt = bench_fn(lambda: tomli_w.dumps(tomllib.loads(txt)), sz, trials, max(1, iters // 3))
        print(f"{name:22s} {sz:9,d} | rtoml={rt_rt['med_mbs']:6.1f} MB/s  tomllib+tomli_w={tl_rt['med_mbs']:6.1f} MB/s")
        results["non_cp_roundtrip"].append({
            "corpus": name, "bytes": sz, "rtoml": rt_rt, "tomllib_tomli_w": tl_rt,
        })

    out_json = pathlib.Path(__file__).resolve().parent / "results.json"
    out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved raw results to {out_json}")


if __name__ == "__main__":
    main()
