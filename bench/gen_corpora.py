"""Generate deterministic, realistic TOML 1.0 corpora for benchmarking."""
from __future__ import annotations

import os
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"


def make_service_block(i: int, heavy_comments: bool = False) -> str:
    lines = []
    if heavy_comments:
        lines.append(f"# ======================================================================")
        lines.append(f"# Service shard {i:04d}: routing, TLS, retry policy, and observability.")
        lines.append(f"# Edited via automated config rollouts; keep inline comments intact.")
        lines.append(f"# Owner: platform-infra@example.com | Tier: {'critical' if i % 5 == 0 else 'standard'}")
        lines.append(f"# ======================================================================")
    else:
        lines.append(f"# Service shard {i:04d} configuration")

    lines.append(f"[services.svc_{i:04d}]")
    lines.append(f'name = "edge-gateway-{i:04d}"  # logical service identifier')
    lines.append(f"enabled = {'true' if i % 7 != 0 else 'false'}  # rollout toggle")
    lines.append(f"port = {8000 + (i % 1000)}  # primary HTTP listener")
    lines.append(f"weight = {round(0.25 + (i % 17) * 0.125, 4)}")
    lines.append(f"max_connections = {1024 * (1 + (i % 8))}")
    lines.append(f"tags = [\"prod\", \"us-west-{(i % 3) + 1}\", \"v{(i % 4) + 1}\", \"shard-{i % 16}\"]")
    lines.append(f"endpoint.scheme = \"https\"")
    lines.append(f"endpoint.host = \"svc-{i:04d}.internal.example.net\"")
    lines.append(f"endpoint.timeout_ms = {150 + (i % 20) * 25}")
    lines.append(f"endpoint.retries = {1 + (i % 5)}")
    lines.append(
        f"tls = {{ min_version = \"1.3\", verify = true, "
        f"session_tickets = {'true' if i % 2 == 0 else 'false'}, cipher_group = \"modern\" }}"
    )
    day = (i % 28) + 1
    month = (i % 12) + 1
    hour = i % 24
    minute = (i * 7) % 60
    sec = (i * 13) % 60
    lines.append(f"created_at = 2026-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{sec:02d}Z")
    lines.append(f"maintenance_date = 2027-{month:02d}-{day:02d}")
    lines.append(f"backup_time = {hour:02d}:{minute:02d}:00")
    lines.append(f"local_updated = 2026-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{sec:02d}.250")
    if heavy_comments:
        lines.append("# Rate limiting bucket parameters (token bucket algorithm).")
        lines.append("# Burst must remain >= 2x steady-state RPS for traffic spikes.")
    lines.append(f"limits.rps = {250 + (i % 50) * 10}  # sustained requests/sec")
    lines.append(f"limits.burst = {500 + (i % 50) * 20}  # burst ceiling")
    lines.append(f"limits.hex_mask = 0xdead_beef")
    if i % 4 == 0:
        lines.append('description = """')
        lines.append(f"Managed edge gateway instance #{i:04d}.")
        lines.append("Supports HTTP/2, gRPC health probes, and graceful draining.")
        lines.append('"""')
    # Array of tables
    for r in range(2):
        if heavy_comments:
            lines.append(f"# Upstream route #{r} for shard {i:04d}")
        lines.append(f"[[services.svc_{i:04d}.routes]]")
        lines.append(f'path = "/api/v{r + 1}/shard-{i % 32}"')
        lines.append(f'methods = ["GET", "POST", "PUT"]')
        lines.append(f"backend_port = {9000 + ((i + r * 7) % 900)}")
        lines.append(f"strip_prefix = {'true' if r == 0 else 'false'}")
        lines.append(f"headers = {{ x_shard = \"{i:04d}\", x_route = \"r{r}\" }}")
    lines.append("")
    return "\n".join(lines)


def build_doc(target_bytes: int, heavy_comments: bool = False, title: str = "service-mesh") -> str:
    header = [
        f"# Top-level {title} configuration",
        "# Generated deterministically for TOML parser & editor benchmarks.",
        "",
        f'title = "{title}"',
        'version = "2.4.1"  # semantic version bumped by release bot',
        "schema_version = 4",
        "debug = false",
        "global_timeout = 30.5",
        "updated_at = 2026-12-23T10:30:00Z",
        'regions = ["us-east-1", "us-west-2", "eu-central-1", "ap-south-1"]',
        "",
        "[meta]",
        'environment = "production"',
        "strict_mode = true",
        "max_shards = 10000",
        "feature_flags = { canary = true, compression = true, trace_sampling = 0.05 }",
        "",
    ]
    parts = ["\n".join(header)]
    size = len(parts[0].encode("utf-8"))
    i = 0
    while size < target_bytes:
        blk = make_service_block(i, heavy_comments=heavy_comments)
        parts.append(blk)
        size += len(blk.encode("utf-8")) + 1
        i += 1
    return "\n".join(parts) + "\n"


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    specs = [
        ("config_4kb.toml", 4 * 1024, True, "config-4kb"),
        ("config_100kb.toml", 100 * 1024, False, "config-100kb"),
        ("config_comment_100kb.toml", 100 * 1024, True, "config-comment-100kb"),
        ("config_1mb.toml", 1024 * 1024, False, "config-1mb"),
    ]
    for name, target, heavy, title in specs:
        txt = build_doc(target, heavy_comments=heavy, title=title)
        out = DATA_DIR / name
        out.write_text(txt, encoding="utf-8")
        print(f"wrote {out.name}: {out.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
