"""Tests for blood_toml: parity, edge cases, API contract, and thread safety."""
from __future__ import annotations

import concurrent.futures
import datetime
import io
import math
import pathlib
try:
    import tomllib
except ImportError:
    import tomli as tomllib  # type: ignore[no-redef]

import blood_toml

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "bench" / "data"


def assert_toml_equal(a, b, path="$") -> None:
    assert type(a) is type(b), (
        f"type mismatch at {path}: {type(a)} vs {type(b)} ({a!r} vs {b!r})"
    )
    if isinstance(a, dict):
        assert list(a.keys()) == list(b.keys()), (
            f"key order/set mismatch at {path}: {list(a.keys())} vs {list(b.keys())}"
        )
        for k in a:
            assert_toml_equal(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list):
        assert len(a) == len(b), f"len mismatch at {path}: {len(a)} vs {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            assert_toml_equal(x, y, f"{path}[{i}]")
    elif isinstance(a, float):
        if math.isnan(a) and math.isnan(b):
            return
        assert a == b, f"float mismatch at {path}: {a!r} vs {b!r}"
        assert math.copysign(1.0, a) == math.copysign(1.0, b), (
            f"float sign mismatch at {path}: {a!r} vs {b!r}"
        )
    elif isinstance(a, datetime.datetime):
        assert a == b, f"datetime mismatch at {path}: {a!r} vs {b!r}"
        assert (a.tzinfo is None) == (b.tzinfo is None), (
            f"tz awareness mismatch at {path}: {a!r} vs {b!r}"
        )
    else:
        assert a == b, f"value mismatch at {path}: {a!r} vs {b!r}"


def _make_synthetic_doc(shards: int = 40) -> str:
    parts = [
        "# Synthetic service config",
        'title = "service-mesh"',
        'version = "1.0.0"  # release version',
        "debug = false",
        "updated_at = 2026-12-23T10:30:00Z",
        'regions = ["us-east-1", "eu-central-1", "ap-south-1"]',
        "",
    ]
    for i in range(shards):
        parts.extend([
            f"# Service shard {i:04d}",
            f"[services.svc_{i:04d}]",
            f'name = "edge-{i:04d}"  # identifier',
            f"enabled = {'true' if i % 3 else 'false'}",
            f"port = {8000 + i}",
            f"weight = {round(0.25 + (i % 7) * 0.125, 4)}",
            f'tags = ["prod", "shard-{i % 8}"]',
            f'endpoint.host = "svc-{i:04d}.internal.example.net"',
            f'tls = {{ min_version = "1.3", verify = true }}',
            f"created_at = 2026-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}T12:00:00Z",
            f"[[services.svc_{i:04d}.routes]]",
            f'path = "/v1/{i}"',
            f'methods = ["GET", "POST"]',
            "",
        ])
    return "\n".join(parts) + "\n"


def test_public_api_metadata() -> None:
    assert blood_toml.__version__ == "0.1.0"
    for name in (
        "TOMLDecodeError",
        "__version__",
        "check",
        "format",
        "load",
        "loads",
        "set_value",
    ):
        assert name in blood_toml.__all__
        assert hasattr(blood_toml, name)
    assert issubclass(blood_toml.TOMLDecodeError, ValueError)
    assert blood_toml.TOMLDecodeError.__module__ == "blood_toml"
    assert blood_toml.TOMLDecodeError.__name__ == "TOMLDecodeError"


def test_buffer_inputs_and_load() -> None:
    doc = '[package]\nname = "demo"\nversion = "0.1.0"\nnums = [1, 2, 3]\n'
    raw = doc.encode("utf-8")
    expected = tomllib.loads(doc)

    assert_toml_equal(blood_toml.loads(raw), expected, "bytes")
    assert_toml_equal(blood_toml.loads(doc), expected, "str")
    assert_toml_equal(blood_toml.loads(bytearray(raw)), expected, "bytearray")
    assert_toml_equal(blood_toml.loads(memoryview(raw)), expected, "memoryview")

    assert blood_toml.check(raw) is True
    assert blood_toml.check(doc) is True
    assert blood_toml.check(bytearray(raw)) is True
    assert blood_toml.check(memoryview(raw)) is True

    assert_toml_equal(blood_toml.load(io.BytesIO(raw)), expected, "load_bytes")
    assert_toml_equal(blood_toml.load(io.StringIO(doc)), expected, "load_str")
    assert_toml_equal(blood_toml.load(io.BytesIO(raw), spec="1.0"), expected, "load_v10")

    # Empty document
    assert blood_toml.loads(b"") == {}
    assert blood_toml.loads("") == {}
    assert blood_toml.check(b"") is True


def test_corpora_parity() -> None:
    files = sorted(DATA_DIR.glob("*.toml")) if DATA_DIR.is_dir() else []
    if files:
        for p in files:
            raw = p.read_bytes()
            txt = raw.decode("utf-8")
            expected = tomllib.loads(txt)
            assert_toml_equal(blood_toml.loads(raw), expected, p.name)
            assert_toml_equal(blood_toml.loads(txt), expected, p.name)
            assert_toml_equal(blood_toml.loads(raw, spec="1.0"), expected, p.name)
            assert blood_toml.check(raw) is True
            assert blood_toml.check(txt) is True
            assert blood_toml.check(raw, spec="1.0") is True
    # Always verify a larger synthetic corpus even when bench/data is absent (e.g. CI).
    syn = _make_synthetic_doc(shards=60)
    syn_b = syn.encode("utf-8")
    expected = tomllib.loads(syn)
    assert_toml_equal(blood_toml.loads(syn_b), expected, "synthetic_bytes")
    assert_toml_equal(blood_toml.loads(syn), expected, "synthetic_str")
    assert_toml_equal(blood_toml.loads(syn_b, spec="1.0"), expected, "synthetic_v10")


def test_edge_cases_and_spec_gating() -> None:
    doc = '''
"" = "empty key"
"a.b" = "dotted literal"
'lit\\nkey' = 'raw\\value'
uni = "hello world \\u00e9 \\U0001F600"
i_neg = -42
i_hex = 0xdead_beef
i_oct = 0o755
i_bin = 0b1010_0101
b_t = true
b_f = false
f_norm = 3.14159
f_neg0 = -0.0
f_inf = inf
f_ninf = -inf
f_nan = nan
dt_z = 2026-12-23T10:30:00.123456Z
dt_off = 2026-12-23T10:30:00+05:30
dt_neg_off = 2026-12-23T10:30:00-07:45
dt_zero_off = 2026-12-23T10:30:00+00:00
dt_local = 2026-12-23T10:30:00.5
d_local = 2026-12-23
t_local = 10:30:00.125
ml_basic = """
line1 \\
    line2
"""
ml_lit = \'\'\'
raw \\n line
\'\'\'
inline = { a = 1, b = { c = [1, 2, 3] } }
[[arr]]
name = "one"
[[arr]]
name = "two"
'''
    assert_toml_equal(blood_toml.loads(doc, spec="1.0"), tomllib.loads(doc), "edge_10")
    assert_toml_equal(blood_toml.loads(doc.encode("utf-8"), spec="1.1"), tomllib.loads(doc), "edge_11")

    v11_doc = 'inline = {\n  a = 1, # comment\n  b = 2,\n}\nesc = "\\x41\\e"\nt = 10:30\n'
    assert blood_toml.check(v11_doc, spec="1.1") is True
    assert blood_toml.check(v11_doc, spec="1.0") is False
    parsed_11 = blood_toml.loads(v11_doc, spec="1.1")
    assert parsed_11["inline"] == {"a": 1, "b": 2}
    assert parsed_11["esc"] == "A\x1b"
    assert parsed_11["t"] == datetime.time(10, 30, 0)

    try:
        blood_toml.loads(v11_doc, spec="1.0")
        raise AssertionError("expected TOMLDecodeError for TOML 1.1 under spec=1.0")
    except blood_toml.TOMLDecodeError:
        pass

    # Invalid spec argument raises ValueError
    try:
        blood_toml.loads(b"a = 1", spec="2.0")
        raise AssertionError("expected ValueError for invalid spec")
    except ValueError as exc:
        assert type(exc) is ValueError


def test_malformed_raises_decode_error() -> None:
    bad_inputs = [
        b"a = ",
        b"a = 1\na = 2\n",
        b"[a\nb = 1",
        b's = "unterminated',
        b"d = 2026-02-30",
        b"n = 999999999999999999999999999999",
        b"k = \xff\xfe",
    ]
    for bad in bad_inputs:
        assert blood_toml.check(bad) is False, f"expected check()==False for {bad!r}"
        try:
            blood_toml.loads(bad)
            raise AssertionError(f"expected TOMLDecodeError for {bad!r}")
        except blood_toml.TOMLDecodeError as exc:
            assert isinstance(exc, ValueError)
            assert "line" in str(exc)


def test_comment_preserving_edit_and_format() -> None:
    src = (
        "# Header comment\n"
        "\n"
        "[package]\n"
        'name = "demo"  # keep this comment\n'
        'version = "1.0.0"  # bump me\n'
        "\n"
        "# Dependencies block\n"
        "[dependencies]\n"
        'serde = { version = "1.0", features = ["derive"] }  # inline table\n'
    )
    edited = blood_toml.set_value(src, "package.version", '"2.0.0"')
    assert "# Header comment" in edited
    assert "# keep this comment" in edited
    assert "# bump me" in edited
    assert "# Dependencies block" in edited
    assert "# inline table" in edited
    assert edited == src.replace('"1.0.0"', '"2.0.0"')

    # Optional tomlkit cross-check if installed in this environment
    try:
        import tomlkit
    except ImportError:
        tomlkit = None
    if tomlkit is not None:
        tk_doc = tomlkit.parse(src)
        tk_doc["package"]["version"] = "2.0.0"
        assert_toml_equal(tomllib.loads(edited), tomllib.loads(tomlkit.dumps(tk_doc)), "vs_tomlkit")

    # CRLF preserved
    crlf_src = src.replace("\n", "\r\n")
    edited_crlf = blood_toml.set_value(crlf_src, "package.version", '"2.0.0"')
    assert edited_crlf == crlf_src.replace('"1.0.0"', '"2.0.0"')

    # Invalid value_toml raises TOMLDecodeError
    try:
        blood_toml.set_value(src, "package.version", "not_valid_toml =")
        raise AssertionError("expected TOMLDecodeError for invalid value_toml")
    except blood_toml.TOMLDecodeError:
        pass

    # Upsert inserts missing key cleanly; conflict raises TOMLDecodeError
    inserted = blood_toml.set_value(src, "package.license", '"MIT"')
    assert tomllib.loads(inserted)["package"]["license"] == "MIT"
    assert "# bump me" in inserted
    try:
        blood_toml.set_value(src, "package.name.sub", '"x"')
        raise AssertionError("expected TOMLDecodeError for conflict path")
    except blood_toml.TOMLDecodeError:
        pass

    # sort_keys + indent options
    unsorted = "z = 1\na = 2\n"
    assert blood_toml.format(unsorted, sort_keys=True) == "a = 2\nz = 1\n"

    # Format comment preservation, semantic invariance, and idempotence
    docs = [("synthetic", _make_synthetic_doc(shards=30))]
    if DATA_DIR.is_dir():
        for p in sorted(DATA_DIR.glob("*.toml")):
            docs.append((p.name, p.read_text(encoding="utf-8")))
    for name, txt in docs:
        fmted = blood_toml.format(txt)
        fmted2 = blood_toml.format(fmted)
        assert fmted == fmted2, f"format not idempotent on {name}"
        assert_toml_equal(tomllib.loads(fmted), tomllib.loads(txt), f"format_semantic:{name}")
        orig_comments = [ln.strip() for ln in txt.splitlines() if ln.lstrip().startswith("#")]
        fmt_comments = {ln.strip() for ln in fmted.splitlines() if ln.lstrip().startswith("#")}
        missing = [c for c in orig_comments if c not in fmt_comments]
        assert not missing, f"format dropped comments in {name}: {missing[:3]}"


def test_multithreaded_stress() -> None:
    doc = _make_synthetic_doc(shards=25)
    raw = doc.encode("utf-8")
    expected = tomllib.loads(doc)
    expected_fmt = blood_toml.format(doc)
    expected_edit = blood_toml.set_value(doc, "services.svc_0010.port", "9999")

    def worker(idx: int) -> int:
        ops = 0
        for j in range(35):
            parsed = blood_toml.loads(raw if (idx + j) % 2 == 0 else doc)
            assert parsed["services"]["svc_0010"]["port"] == 8010
            if j % 5 == 0:
                assert_toml_equal(parsed, expected, f"t{idx}_{j}")
            assert blood_toml.check(raw) is True
            assert blood_toml.check(b"bad = [") is False
            if j % 3 == 0:
                got_edit = blood_toml.set_value(doc, "services.svc_0010.port", "9999")
                assert got_edit == expected_edit
            if j % 4 == 0:
                got_fmt = blood_toml.format(doc)
                assert got_fmt == expected_fmt
            if j % 7 == 0:
                try:
                    blood_toml.loads(b"dup = 1\ndup = 2\n")
                    raise AssertionError("expected TOMLDecodeError")
                except blood_toml.TOMLDecodeError:
                    pass
            ops += 1
        return ops

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        counts = list(pool.map(worker, range(8)))
    total = sum(counts)
    assert total == 280


def main() -> None:
    tests = [
        test_public_api_metadata,
        test_buffer_inputs_and_load,
        test_corpora_parity,
        test_edge_cases_and_spec_gating,
        test_malformed_raises_decode_error,
        test_comment_preserving_edit_and_format,
        test_multithreaded_stress,
    ]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"ALL {len(tests)} TEST GROUPS PASSED")


if __name__ == "__main__":
    main()
