# EasyTier manager final image acceptance

Run after building the x86-64 EFI candidate from the current profile:

```sh
scripts/tests/integration/easytier-manager/run.sh
```

The runner creates its own network namespace, two QEMU/KVM + OVMF guests, LAN/WAN TAPs, test-only Core peers, and a named real Playwright browser session. It boots the image at `bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`; it does not inject the manager or UI into a guest. The image must contain all three local packages.

Requirements: noninteractive `sudo -n unshare`, KVM access, `qemu-system-x86_64`, `qemu-img`, OVMF, `iproute2`, Python 3 with `pexpect`, Node, `playwright-cli`, and Chrome. The test creates only synthetic RFC 5737 WAN traffic and synthetic network IDs/secrets. It does not connect outside the isolated namespace.

The QEMU, browser, and namespace helpers are kept alongside the acceptance script. The test no longer imports the temporary manager prototype.

The saved r8 image can be tested with fully synthetic configuration and credentials:

```sh
scripts/tests/integration/easytier-manager/run-r8-migration.sh
```

This boots a clean overlay of the repository-built r8 firmware in the isolated
namespace, writes only a synthetic legacy TOML, verifies the r8 backup, upgrades
to the candidate, imports and applies the synthetic config in the browser, then
force-flashes r8 and restores the saved synthetic backup. The backup is copied to
the test host so the downgrade does not depend on the flash disk preserving `/tmp`.
The work directory contains test accounts and synthetic values; remove it after the run.

Work files go under `tmp/easytier-web-manager-acceptance/`. They include synthetic test credentials, browser state, disk overlays and serial logs. Delete that directory after the run. The JSON result omits credentials. A failure leaves the result and logs available for diagnosis.

The current suite covers package installation and modes, authenticated LuCI routing, English/Chinese translations and English fallback, browser creation and lifecycle of A/B/C, separate RPC and EasyTier listener ports, delayed cross-network and privacy-mode response races, single-flight writes, global STUN dispatch, stale no-heartbeat lock recovery while fresh locks stay busy, targeted B restart while continuous A probes run, ACL deny and allow behavior through the real browser and peer traffic, invalid and successful last-good restores with draft preservation, duplicate-port rejection for listener paths, unclean recovery of active/draft/last-good files, committed transaction cleanup and cleanup-only residuals that preserve a live instance, read-only diagnostics, privacy-mode DOM and clipboard clearing, native firewall isolation, full manager backup/restore contents, and a same-version image `sysupgrade` followed by cold boot and A/B peer traffic. The r8 migration runner separately tests the saved legacy firmware, image upgrade, manager takeover, force rollback, and synthetic backup restoration. The suites use only the isolated private lab and synthetic credentials; they do not claim public Internet behavior, production firewalls or hardware compatibility.
