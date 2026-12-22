"""Reusable parsing and assertion helpers for isolated EasyTier acceptance."""

from __future__ import annotations

import re

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
PING_SUMMARY_RE = re.compile(
    r"(\d+)\s+packets?\s+transmitted,\s*(\d+)\s+(?:packets\s+)?received"
    r"(?:,\s*[+-]?\d+\s+(?:errors|duplicates))*,?\s*([0-9]+(?:\.[0-9]+)?)%\s+packet\s+loss",
    re.I,
)
PING_RC_RE = re.compile(r"(?:^|\s)ping_rc=(\d+)(?:\s|$)")


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text or "")


def parse_ping(output: str):
    """Parse the last BusyBox/iputils ping summary; return None when incomplete."""
    plain = strip_ansi(output)
    matches = list(PING_SUMMARY_RE.finditer(plain))
    if not matches:
        return None
    match = matches[-1]
    transmitted = int(match.group(1))
    received = int(match.group(2))
    loss = float(match.group(3))
    return {
        "transmitted": transmitted,
        "received": received,
        "loss_percent": loss,
    }


def parse_ping_rc(output: str):
    """Extract an appended ping_rc=N marker when the probe shell records it."""
    matches = PING_RC_RE.findall(strip_ansi(output))
    return int(matches[-1]) if matches else None


def ping_outcome(output: str, rc: int | None, transmitted: int, expect_success: bool):
    """Strict connectivity verdict: exit code, sent/received counts and exact loss."""
    summary = parse_ping(output)
    if summary is None:
        return False, {"reason": "missing_parseable_summary", "rc": rc}
    if rc is None or isinstance(rc, bool) or not isinstance(rc, int):
        return False, {"reason": "missing_exit_code", "summary": summary}
    if summary["transmitted"] != transmitted:
        return False, {"reason": "transmitted_count_mismatch", "expected": transmitted, "summary": summary}
    if expect_success:
        ok = (rc == 0 and summary["received"] == transmitted and summary["loss_percent"] == 0.0)
        reason = None if ok else "expected_exact_success"
    else:
        ok = (rc != 0 and summary["received"] == 0 and summary["loss_percent"] == 100.0)
        reason = None if ok else "expected_exact_failure"
    return ok, {"reason": reason, "rc": rc, "summary": summary}


def route_uses_device(route_output: str, device: str) -> bool:
    plain = strip_ansi(route_output)
    if not device or device not in plain:
        return False
    return re.search(r"(?:^|\s)dev\s+" + re.escape(device) + r"(?:\s|$)", plain) is not None


def parse_shell_probe_record(line: str):
    """Parse `<start> <rc> <route_ok> <loss_percent>% packet loss` records.

    The older three-field form without route_ok remains accepted for callers that
    only probe packet loss; continuous dual-machine probes must require route_ok.
    """
    plain = strip_ansi(line).strip()
    words = plain.split()
    if len(words) < 4 or not words[0].isdigit() or not re.fullmatch(r"\d+", words[1]):
        return None
    match = re.search(r"(?:^|\s)([0-9]+(?:\.[0-9]+)?)%\s+packet\s+loss(?:\s|$)", plain)
    if not match:
        return None
    record = {"start": int(words[0]), "rc": int(words[1]), "loss_percent": float(match.group(1))}
    if len(words) >= 5 and words[2] in ("0", "1"):
        record["route_ok"] = words[2] == "1"
    return record
