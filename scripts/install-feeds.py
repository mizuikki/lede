#!/usr/bin/env python3
"""Install enabled feeds in configuration order with the EasyTier collision guard."""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("feed_lock", ROOT / "scripts/feed-lock.py")
feed_lock = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(feed_lock)

EASYTIER_FEED = "easytier_official"
EASYTIER_PACKAGES = ("luci-app-easytier", "easytier-noweb")


def install_feeds(root: Path, selected: list[str] | None = None) -> list[list[str]]:
    configured = feed_lock.parse_feeds(root / "feeds.conf.default")
    configured_names = [feed["name"] for feed in configured]
    selected_names = set(selected or configured_names)
    unknown = sorted(selected_names - set(configured_names))
    if unknown:
        raise feed_lock.LockError("unknown configured feed(s): " + ", ".join(unknown))

    commands = []
    for name in configured_names:
        if name not in selected_names:
            continue
        if name == EASYTIER_FEED:
            command = ["./scripts/feeds", "install", "-p", EASYTIER_FEED, *EASYTIER_PACKAGES]
        else:
            command = ["./scripts/feeds", "install", "-a", "-p", name]
        subprocess.run(command, cwd=root, check=True)
        commands.append(command)
    return commands


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("feeds", nargs="*", help="install only these feeds, in configured order")
    args = parser.parse_args()
    try:
        install_feeds(args.root.resolve(), args.feeds or None)
    except (feed_lock.LockError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
