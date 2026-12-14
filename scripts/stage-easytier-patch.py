#!/usr/bin/env python3
"""Apply the repository-maintained patch to the pinned official EasyTier feed."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("feed_lock", ROOT / "scripts/feed-lock.py")
feed_lock = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(feed_lock)


def stage_patch(root: Path, lock: dict) -> None:
    patch = feed_lock.easytier_patch_spec(lock)
    if not patch:
        raise feed_lock.LockError("feed lock has no EasyTier official maintenance patch")
    patch_path = root / patch["path"]
    feed_path = root / "feeds" / patch["feed"]
    if not patch_path.is_file():
        raise feed_lock.LockError(f"EasyTier maintenance patch is missing: {patch_path}")
    actual = hashlib.sha256(patch_path.read_bytes()).hexdigest()
    if actual != patch["sha256"]:
        raise feed_lock.LockError("EasyTier maintenance patch differs from the feed lock")
    if not (feed_path / ".git").exists():
        raise feed_lock.LockError(f"official EasyTier feed is not installed: {feed_path}")

    if feed_lock.easytier_patch_matches(feed_path, patch_path):
        print("EasyTier official maintenance patch is already staged", flush=True)
        return
    current = feed_lock.run(["git", "-C", str(feed_path), "diff", "--no-ext-diff", "--binary", "HEAD"], check=False)
    if current.returncode or current.stdout:
        raise feed_lock.LockError("official EasyTier feed has modifications outside the maintained patch")

    feed_lock.run(["git", "-C", str(feed_path), "apply", "--check", str(patch_path)])
    feed_lock.run(["git", "-C", str(feed_path), "apply", str(patch_path)])
    # git apply creates new files as untracked. Include only patch-owned additions
    # in diff HEAD, without staging their contents, for matching and idempotence.
    additions = [relative for relative in sorted(feed_lock.easytier_patch_paths(patch_path))
                 if (feed_path / relative).is_file() and feed_lock.run(
                     ["git", "-C", str(feed_path), "ls-files", "--error-unmatch", "--", relative],
                     check=False).returncode]
    if additions:
        feed_lock.run(["git", "-C", str(feed_path), "add", "--intent-to-add", "--", *additions])
    if not feed_lock.easytier_patch_matches(feed_path, patch_path):
        raise feed_lock.LockError("staged EasyTier feed does not match the maintained patch")
    print("Staged EasyTier official fail-closed patch", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--lock-file", type=Path, default=None)
    args = parser.parse_args()
    try:
        lock_path = args.lock_file or (args.root / ".github/feed-lock.json")
        lock = feed_lock.load_lock(lock_path)
        stage_patch(args.root.resolve(), lock)
    except (feed_lock.LockError, OSError, subprocess.CalledProcessError, KeyError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
