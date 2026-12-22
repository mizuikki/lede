# EasyTier manager final image acceptance

Run after building the x86-64 EFI candidate from the current profile:

```sh
scripts/tests/integration/easytier-manager/run.sh
```

The runner creates its own network namespace, two QEMU/KVM + OVMF guests, LAN/WAN TAPs, test-only Core peers, and a named real Playwright browser session. It boots the image at `bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`; it does not inject the manager or UI into a guest. The image must contain all three local packages. Real KVM/LuCI/power-loss acceptance runs only in this isolated lab; offline unit tests do not substitute for it.

Requirements: noninteractive `sudo -n unshare`, KVM access, `qemu-system-x86_64`, `qemu-img`, OVMF, `iproute2`, Python 3 with `pexpect`, Node, `playwright-cli`, and Chrome. The test creates only synthetic RFC 5737 WAN traffic and synthetic network IDs/secrets. It does not connect outside the isolated namespace.

The QEMU, browser, and namespace helpers are kept alongside the acceptance script. The test no longer imports the temporary manager prototype.

Work files go under `tmp/easytier-web-manager-acceptance/`. They include synthetic test credentials, browser state, disk overlays and serial logs. Delete that directory after the run. The JSON result omits credentials. A failure leaves the result and logs available for diagnosis.

The current suite covers v2 package installation and modes, authenticated LuCI routing, English/Chinese translations and English fallback, browser creation (saved disabled) and lifecycle of A/B/C/D/E through the overview table, separate RPC and listener ports, tokened enable/disable and delete, delayed cross-network and privacy-mode response races, single-flight saves, global STUN dispatch without a selected RPC port, stale no-heartbeat lock recovery while fresh locks stay busy, targeted B restart while continuous A probes run, ACL deny and allow behavior through the real browser and peer traffic, invalid and successful last-good restores (active/last_good swap), duplicate listener-port rejection including ws/wss path listeners, unclean recovery of active/last_good files with generation/revision restore, committed transaction cleanup and cleanup-only residuals that preserve a live instance, read-only diagnostics projections, privacy-mode DOM and clipboard clearing, native firewall isolation, full manager backup/restore contents (UCI generation/revision, active, last_good, device ownership), and a same-version image `sysupgrade` followed by cold boot and A/B peer traffic. The suites use only the isolated private lab and synthetic credentials; they do not claim public Internet behavior, production firewalls or hardware compatibility.
