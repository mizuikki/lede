# Upstream Synchronization: Implementation and Deployment

This repository implements a candidate-based upstream synchronization workflow.
It can only be started manually with `workflow_dispatch`; no `schedule` is
configured. As of 2026-12-11, deployment of the automation on GitHub and the
production release workflow still require separate validation. Historical entries
below do not describe the current feed lock or build state.

## 2026-12-28 — Upstream Sync, Full Feed Refresh, and x86_64 Build Validation

Local `master` (`192b2ca45`) was merged with upstream `coolsnowwolf/lede`
`master` (`459a4afee`, 96 commits ahead of the previous baseline `d56e7fec3`;
`1076 files changed, 407758 insertions(+), 13468 deletions(-)`). The two-parent
merge commit is `f3f374f23`, followed by `4cc14a2d2` pinning
`.github/upstream-state.json` to `upstream_sha=459a4afee815348081e923eef144f497245c17e4`
and `fork_base_sha=192b2ca4578cfbd553a0315d39684b55ac509742`. No push was
performed.

### Merge Resolution

- `.github/workflows/openwrt-ci.yml`: resolved the modify/delete conflict (deleted
  upstream) by keeping the fork version (`--ours`), preserving `source_provenance`
  requirements.
- `.github/workflows/build-*.yml`: retained all 16 new upstream per-target
  workflows untouched; YAML inspection confirmed all 16 define only manual
  `workflow_dispatch` triggers.
- Disjoint auto-merged overlapping files verified to retain both fork and
  upstream changes:
  - `include/image.mk`: fork `Image/pad-to` `iflag=fullblock` fix and upstream
    `DEVICE_INITRD` support retained.
  - `package/base-files/Makefile`: fork `192.168.5.1` / `192.168.5.255` defaults
    and upstream `+(USE_APK||SIGNED_PACKAGES):openwrt-keyring` dependency retained.
  - `package/base-files/image-config.in`: fork `192.168.5.1` / `192.168.5.255`
    preinit defaults and upstream `VERSION_REPO` / `VERSION_NUMBER` layout
    updates retained.
  - `target/linux/airoha/image/an7581.mk`: upstream `wpad-openssl` update on EVB
    profiles and fork `an7581-chainloader`, `gemtek_w1700k-ubi`, and
    `nokia_xg-040g-md` definitions retained.

### Feed Refresh and Component Versions

`scripts/apply-profile.sh x86_64-passwall-docker --sync-all-feeds` ran
transactionally and updated `.github/feed-lock.json` (committed as `0cc5bd63d`,
installed lock digest
`15e5685b7d3bd0a436d9dd59b10bad95f5bbdeec54ee96d192650f244121a4af`). The first
invocation aborted cleanly during `sync-official-perl.sh` due to a transient DNS
resolution error for `github.com` without modifying installed feeds; the retry
succeeded after confirming reachability. Five of seven enabled feeds and the
`official_perl` overlay advanced; `routing` and `telephony` were unchanged:

| Feed / Overlay | Branch | Revision |
| --- | --- | --- |
| `passwall_packages` | `main` | `21737c8705fe` -> `d7933a0dec40` |
| `passwall_luci` | `main` | `799bda609978` -> `7a5a287980a3` |
| `packages` | `master` | `4b544593f6a2` -> `5329ac8f76e6` |
| `luci` | `openwrt-25.12` | `5ffdc33cb359` -> `94affe49d2e6` |
| `routing` | `main` | `2d0f967bd6bd` (unchanged) |
| `telephony` | `master` | `d3bcb153813b` (unchanged) |
| `helloworld` | `dev` | `82851899f9f6` -> `123cbb2d34d3` |
| `official_perl` overlay | `openwrt-25.12` | `9e2f5d8e57f1` -> `8d895c05a769` |

The `official_perl` tree remained `3f9c91c2df07263377010d5834640d26ce30a2e4`
(`sha256: cef13e1754ce2e1ea904ac51f8bc48e08f830c0a57ab1f8bc1a887f0bb3923aa`),
and the staged `dockerd` patch retained `sha256:
324f61d01039d723085619229d592f4a6ce456e9556e873bdb3228c00b061325`. OpenWrt Go
remained `1.27.4` (matching the existing host `go-cross` binary), so no Go host
rebuild was required.

The expanded `.config` retained `# CONFIG_USE_APK is not set`,
`CONFIG_PACKAGE_opkg=y`, `CONFIG_LINUX_6_18=y`, `CONFIG_TARGET_ROOTFS_EXT4FS=y`,
`CONFIG_TARGET_ROOTFS_PARTSIZE=4096`, `CONFIG_GCC_VERSION="13.3.0"`, and
`CONFIG_VERSION_REPO="http://mirrors.pku.edu.cn/immortalwrt/releases/24.10.7"`.
The upstream default `VERSION_NUMBER` in `include/version.mk` advanced to
`25.12.7`. `include/target.mk` adds `luci-app-design-config` to default
packages; in `feeds/luci`, `luci-theme-design` provides
`luci-app-design-config` directly (`CONFIG_DEFAULT_luci-app-design-config=y`,
`CONFIG_PACKAGE_luci-theme-design=y`). No forbidden packages (`zerotier`,
`luci-app-ssr-plus`, legacy `easytier`, or `easytier-next`) were selected.

Key versions recorded in `bin/targets/x86/64/openwrt-x86-64-generic.manifest`:

- `kernel`: `6.18.71-1-7b4769203cf3bca884f7eea69c02e2ed`
- `opkg`: `2025-11-05-80503d94-1`
- `dropbear`: `2026.95-1`, `uhttpd`: `2026-11-05-93b05e0b-2`
- `sing-box`: `1.14.11-1` (up from `1.14.9`)
- `xray-core`: `26.12.22-1` (up from `26.11.9`)
- `luci-app-passwall`: `26.12.26-r1` (up from `26.12.1`)
- `dockerd` / `docker`: `29.6.1-1`, `docker-compose`: `5.5.0-1`
- `easytier-noweb`: `2.7.0-1`, `easytier-manager`: `2.0.3-1`,
  `luci-app-easytier-manager`: `2.0.3-r1`
- `dri-render-permissions`: `0.1.0-1`
- `luci-theme-design`: `7.2-r20261227` (provides `luci-app-design-config`)
- `et-route-a`: `1`, `haproxy`: `3.2.16-1`

### Validation Results

- Source-mode fork contract (`scripts/verify-fork-contract.py --mode source`):
  passed (`success: true`, 0 errors).
- Unit test suite (`OPENWRT_KCONFIG_ROOT="$PWD" python3 -B -m unittest discover
  -s scripts/tests -v`): 169 tests passed in 28.101s, 0 skipped.
- Pre-build and post-build `verify-fork-contract.py --mode build --config
  .config`, `check-build-inputs.py --goal world --config .config`, and
  `feed-lock.py verify --root . --lock .github/feed-lock.json --feeds-conf
  feeds.conf.default`: all passed.
- Stale outputs under `bin/targets/x86/64` and `bin/packages` were cleared prior
  to compiling so the fresh local OPKG index and artifact checks reflect only
  this build.
- Full 12-core build (`make -j"$(nproc)" download && make -j"$(nproc)"`)
  succeeded cleanly in 54m51s (52s download, 53m59s compile).
- `scripts/check-build-artifacts.py --root bin`: passed (`manifest_count: 1`,
  `ipk_count: 478`, all required packages present, 0 forbidden packages).
- Target firmware `bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`:
  `284589662` bytes, SHA-256
  `bd81c924df178b11f6fca02b694812734d0c36199dcce292802d80cbe47672a8`; all
  entries in `sha256sums` verified.
- Read-only image inspection: whole-file `gzip -t` exited 2 due to the appended
  516-byte `fwtool` signature trailer; `fwtool -s` extracted the signature (exit
  0) and `gzip -t` passed on the stripped stream (exit 0). Partition 2 (4096 MiB
  ext4 rootfs) passed `e2fsck -f -n` (exit 0; `5352/262144 files`,
  `195640/1048576 blocks`) and matched the standalone
  `openwrt-x86-64-generic-ext4-rootfs.img.gz` image byte for byte.
- Unchanged inherited issue: `sfdisk` still reports a GPT PMBR size mismatch
  (`8520224 != 8520254`) and a corrupt/missing backup GPT table at the end of
  the combined image.
- Unverified items: QEMU or physical UEFI boot/sysupgrade, live Passwall
  forwarding, Docker egress, EasyTier peer connectivity, non-x86 targets, and
  pushing `master` to `origin`.

## 2026-12-11 — Feed Refresh and x86_64 Firmware Acceptance

`scripts/apply-profile.sh x86_64-passwall-docker --sync-all-feeds` synchronized
all eight enabled feeds, and `make -j"$(nproc)"` completed successfully.
`passwall_packages` advanced to `21737c8705fe`, `packages` to `4b544593f6a2`,
and `luci` to `5ffdc33cb359`. The other five feed revisions and the Perl and
dockerd overlays retained their pins. The refresh moved Sing-box from 1.14.8
to 1.14.9. [Feed lock](../.github/feed-lock.json)

The build-mode fork contract, feed-lock verification, and artifact package
checks passed. The build produced one firmware manifest and 481 IPKs. The 474
installed package names and versions in the image matched the manifest, and
all ten signed IPK repository indexes passed verification. The generated
checksums and firmware signature verified successfully. Removing the appended
signature for validation exposed a complete gzip stream. The standalone rootfs
matched the combined image's 4 GiB ext4 partition byte for byte and passed
read-only `e2fsck`.

The tested firmware was `openwrt-x86-64-generic-ext4-combined-efi.img.gz` from
`bin/targets/x86/64`. OpenWrt 24.10.5 with Linux 6.18.67 booted under QEMU/KVM
with UEFI. A same-version `sysupgrade` on a disposable disk snapshot wrote the
image and rebooted successfully. The test hostname and LAN address
`192.168.5.1` persisted, and Docker restarted. The default DHCP configuration
used start `110` and limit `145`. After LuCI login, the Passwall, Dockerman,
and EasyTier pages returned HTTP 200. Docker 29.6.1 and Compose 5.5.0 ran a local
test image, and a bridge container reached an isolated HTTP endpoint through
the VM's WAN interface. Sing-box 1.14.9, Xray 26.11.9, and EasyTier Core 2.7.0
reported their versions in the VM.

GRUB reported `can't find command 'search'` on initial boot and after upgrade,
then continued booting. The combined image still has a readable primary GPT,
a missing backup GPT, and a protective MBR size mismatch. `sysupgrade` also
reported `Image metadata not present` and completed successfully. Physical
UEFI boot and upgrade, live Passwall forwarding, EasyTier peer connectivity,
and the isolated HTTP proxy's runtime behavior remain unverified.
[GRUB configuration](../target/linux/x86/image/grub-efi.cfg)
[Disk image generation](../scripts/gen_image_generic.sh)

## 2026-12-11: Official EasyTier and Isolated Sing-box HTTP Proxy Integrated

The locked feed set now includes `easytier_official` at order 8, pinned to
`9c51d3f8d2bf` from the official EasyTier LuCI repository, while retaining the
seven existing feed revisions and the Perl/dockerd overlays.
`scripts/install-feeds.py` installs feeds in configuration order and installs
only `luci-app-easytier` and `easytier-noweb` (2.7.0) from `easytier_official`,
leaving `easytier` provided by `packages` and disabled in the x86_64 profile.
Feed transactions automatically stage
`patches/easytier_official/100-fail-closed.patch` to make `easytier-noweb`
download/extraction failures fatal, disable runtime binary downloads in the
LuCI init script, and stop startup after failed configuration validation. The
local `package/et-route-a` package ships an isolated Sing-box HTTP proxy
(`et-http-proxy`, bound only to `10.144.0.1:10809`, running as `etproxy`
UID/GID 5567 with `CAP_NET_ADMIN` via `procd-ujail`, `0600` ownership/mode
checks, `respawn 3600 5 0`, placeholder credentials/VLESS IP/UUID/TLS SNI, and
private/reserved CIDR rejection before and after `action: resolve` via
`safe-dns` detoured through `overseas`), along with a UID-scoped
`/etc/nftables.d/` OUTPUT template, independent `ra_*` UCI references (omitting
WAN transport input), and an EasyTier 2.7.0 TOML/ACL draft. EasyTier defaults
remain disabled, and `et-http-proxy` has a startup symlink in the image but
exits safely without listening while its configuration is missing, contains
placeholders, or fails permission/structure checks.

The x86_64 profile and fork contract now require `luci-app-easytier`,
`easytier-noweb`, `et-route-a`, and `procd-ujail`, retain OPKG, disable APK and
conflicting EasyTier packages, and check package provider links. Profile
expansion (`--defconfig-only`), locked feed sync, feed-lock verification,
build-mode fork-contract checks, targeted IPK builds, 93 unit tests (1 opt-in
skipped), and the real Kconfig integration test passed. A subsequent full build
(`make -j"$(nproc)" download` and `make -j"$(nproc)"`, ~41m33s) produced
`bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`
(284,148,483 bytes, ~271 MiB), its manifest, and 481 IPKs; after moving three
stale pre-build ZeroTier IPKs to an ignored temp directory and rebuilding the
package index, `check-build-artifacts.py` passed, confirming the EasyTier and
proxy packages are present while ZeroTier, `easytier` 2.6.4, `easytier-next`,
`luci-app-easytier-next`, and `luci-app-ssr-plus` are absent. Read-only image
inspection verified the extracted gzip member (whole-file `gzip -t` exited 2
due to the appended `fwtool` signature trailer), `fwtool` signature extraction,
`e2fsck -f -n` on the 4 GiB ext4 root partition, and `debugfs` checks of OPKG
state, `etproxy`, `easytier-core`, init scripts, and `/usr/share/et-route-a/`
templates. The inherited upstream PMBR/backup-GPT layout issue is unchanged;
device boot, upgrade, authentication, one-way isolation, proxy-jump and
DNS-rebinding defense, and restart lifecycle remain pending runtime verification.

## 2026-12-11: Full Feed Refresh, Profile Build, and Firmware Checks

Following the subsequent request, `README.md` was read and its "Synchronize all
feeds (update all packages) + build with a profile" procedure was executed:

```sh
scripts/apply-profile.sh x86_64-passwall-docker --sync-all-feeds
make -j"$(nproc)" download
make -j"$(nproc)"
```

Synchronization and compilation ran sequentially on the current `master` branch,
using the existing local build directories. As described in the README, the
synchronization helper validates a temporary feed snapshot before replacing the
installed feeds and retains backups. No worktree, container, or virtual machine
was created. A full refresh updates package definitions in every enabled feed;
the profile still determines which packages are compiled and installed in firmware.

All seven enabled feeds were synchronized and installed. Five revisions advanced;
routing and telephony had no new upstream commits and retained their revisions.
The current lock is committed in `.github/feed-lock.json`:

| Feed | Current revision |
| --- | --- |
| passwall_packages | `009e8168cbbe` |
| passwall_luci | `799bda609978` |
| packages | `29b594d46b98` |
| luci | `bc0d6b867dd7` |
| routing | `2d0f967bd6bd` |
| telephony | `d3bcb153813b` |
| helloworld | `82851899f9f6` |

The official Perl overlay was also refreshed to `9e2f5d8e57f1` from
`openwrt/packages:openwrt-25.12`, and the local dockerd patch remains installed.
Sing-box was updated to 1.14.8; Xray remains at 26.11.9. The installed Go compiler
was 1.27.3, while the refreshed packages feed selects 1.27.4. Following the README,
`make package/feeds/packages/golang/host/clean` and
`make -j"$(nproc)" package/feeds/packages/golang/host/compile V=s` were run first.
Compilation continued after the local OpenWrt Go compiler was successfully rebuilt
as 1.27.4. Build input checks were not bypassed.

### Validation Results

- Synchronization and profile expansion succeeded. Source downloads and the full
  build both completed successfully with all 12 cores. Host tools and selected
  packages for the refreshed feeds were built.
- All 83 tests passed, including real Kconfig regression checks with the current feeds.
- Post-build checks of build inputs, the fork contract, feed revisions, and overlays
  passed. The installed lock matches the newly committed lock.
- Artifact checks passed: one firmware manifest and 480 IPKs. Required Passwall
  packages and shared backends are present; no SSR Plus+ application or language
  package was found.
- Reading the root partition extracted directly from the new firmware confirmed
  installed Sing-box 1.14.8, Xray 26.11.9, Passwall 26.12.1, and Docker/dockerd
  29.6.1. OPKG remains the package manager. The new manifest also contains HAProxy
  3.2.16 and an updated Design theme.
- The firmware gzip stream is complete. The primary GPT is readable; the boot
  partition is 64 MiB and the root partition is 4096 MiB. The ext4 root partition
  extracted from the actual firmware passed `e2fsck -f -n` with exit code 0.
- Read-only `debugfs` checks of the actual firmware confirmed OPKG installation
  state, DHCP start/limit `110/145`, and the Docker network initialization script.
  The firmware was neither mounted nor executed.

Disk layout checks exposed an existing GPT issue in the image generation flow:
`sfdisk --json` reports a PMBR size mismatch and a corrupt backup GPT that is not at
the end of the file. Reading the location declared by the primary header returned
zeros. Further investigation corrected the earlier description that the backup
GPT had been "zeroed": the default `ptgen` invocation does not generate a backup
GPT, and the x86 caller supplies neither `-d` nor `-b` to enable it. An existing
backup table was therefore not overwritten. Trailing zero padding covers that
location and extends the file beyond the backup location declared by the primary GPT.

Attribution checks confirmed that `scripts/gen_image_generic.sh`,
`target/linux/x86/image/Makefile`, and `tools/firmware-utils/Makefile` match the
fetched `coolsnowwolf/lede` upstream. The zero-padding statement dates to the
upstream commit [x64: fix grub2 booting](https://github.com/coolsnowwolf/lede/commit/a3f1e837fde8f4cebcd41fa7be7dec35d599bc69)
on 2021-06-15. This fork's profile, image padding fix, and feed refresh did not
introduce the behavior. Running the local `ptgen` separately with the same
64 MiB/4096 MiB partition parameters produced a file of only 17408 bytes before any
zero padding; the backup header was already absent. Padding then made zeros at
that location readable. The issue therefore comes from the inherited upstream
image generation flow. Although the primary GPT and ext4 root partition are
readable, the disk layout check cannot be recorded as fully passing. Backup GPT
repair and device boot/upgrade validation remain separate work.

The current firmware is
`bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`, approximately
263 MiB, with Linux 6.18.67, GCC 13.3.0, and a 4096 MiB ext4 root partition.
Logs and read-only firmware inspection files are in `tmp/feed-refresh-20261211/`.
No QEMU or hardware boot, container egress, or proxy forwarding test was performed.
Nothing was pushed or released. The same-day source synchronization entry below
used the feed lock and firmware from before this refresh and is historical only.

## 2026-12-11: ZeroTier Removed from the x86_64 Profile

After the firmware build above, the x86_64 profile was changed to explicitly
disable the ZeroTier core package, LuCI application, and the `zh-cn`, `ru`, and
`zh-tw` language packages. The fork contract now requires those Kconfig symbols
to remain disabled and rejects the corresponding package names and language
package prefix in build artifacts. The real Kconfig regression also checks that
the shared `kmod-tun`, `ip-full`, `libstdcpp`, `libminiupnpc`, `libnatpmp`, and
`libatomic` packages remain selected.

Profile expansion, the build-mode fork contract, and feed-lock verification
passed. The full unit suite ran 83 tests: 82 passed and the opt-in Kconfig test
was skipped without its environment setting. Running that real Kconfig test with
`OPENWRT_KCONFIG_ROOT` set passed separately. Feed-lock verification used
`feeds.conf.default`, since this checkout has no `feeds.conf`. No full firmware
build was run after the profile change. The firmware and package artifacts
described above therefore reflect the earlier profile and do not yet verify
ZeroTier's removal from generated images. The ZeroTier profile change did not
modify the ZeroTier package sources or feed lock.

## 2026-12-11: Local master Synchronization and Validation

As requested, upstream was merged directly into the current `master`. Compilation
and tests used the existing local source, feeds, and build directories. No
worktree, container, virtual machine, or separate build environment was created.
The plan was moved to the ignored `tmp/upstream-sync-plan-2026-12-11.md` and was not committed.

Initially, local `master` matched `origin/master`; the only working-tree item was
the untracked plan. After another fetch, upstream was still `d56e7fec3`
(2026-12-10). Since the previously merged `cd2addbfd`, there were 13 commits and
429 changed files, with 3608 insertions and 2726 deletions. A normal merge preserved
upstream history. History was not rewritten, and nothing was pushed.

The merge had no conflicts. `.gitignore`, `package/base-files/Makefile`, and
`package/base-files/image-config.in` had changes on both sides and merged
automatically, retaining local content and adding upstream rules. Airoha U-Boot,
Qualcomm IPQ60xx, Rockchip device customizations, and image/ext4 fixes were retained.
`.github/upstream-state.json` was updated in its existing format with the upstream
revision and the fork position before the merge.

### Package Manager and Build Configuration

Upstream now defaults to `USE_APK=y` with `apk-openssl` and updates APK packaging,
dependencies, installation scripts, ImageBuilder, and Tencent Cloud OpenWrt 25.12.6
repository configuration. All source changes were merged. For this build, the
x86 Passwall/Docker profile explicitly sets:

```text
# CONFIG_USE_APK is not set
CONFIG_PACKAGE_opkg=y
```

Existing artifact and release checks use IPK, so this profile retains OPKG. APK
migration requires separate artifact, package management UI, repository, and
upgrade compatibility validation. The existing fork contract now requires OPKG
and disables APK, and the real Kconfig regression was extended. The source checker
only allows disabled package symbols to be omitted when their dependencies are
off. Global build options such as `USE_APK` must remain explicit in the generated
configuration, preventing omitted options from passing unnoticed. Regressions
cover enabling APK, removing its disabled declaration, disabling or removing
OPKG, and changing both the profile and generated configuration together.

This build retained the committed lock for all seven feeds. Installed checkouts
and the installed lock matched it. Because no reinstallation or refresh was
needed, `scripts/apply-profile.sh x86_64-passwall-docker --defconfig-only` regenerated
`.config` from the profile without invoking the transaction that prepares a
separate feed snapshot. Both Passwall feeds remain ahead of packages and
helloworld; LuCI tracks `openwrt-25.12`, and video remains disabled. Official Perl
and dockerd overlay checks passed.

The generated configuration selects x86_64 generic, Linux 6.18.67, GCC 13.3.0, and
a 4096 MiB ext4 root partition. SquashFS and the SSR Plus+ application/language
packages are disabled. Upstream Linux 7.3.8 and optional GCC 16.2.0 support were
merged but not selected. The source contract confirmed that LAN `192.168.5.1`,
DHCP start/limit `110/145`, and Docker network initialization rules were retained.

### Validation

- `OPENWRT_KCONFIG_ROOT="$PWD" python3 -B -m unittest discover -s scripts/tests -v`:
  all 83 tests passed, with none skipped, including real local Kconfig expansion
  and the new package manager regression.
- `scripts/verify-fork-contract.py --mode source`,
  `--mode build --config .config`, and
  `check-build-inputs.py --goal build --config .config` passed. Configuration,
  package providers, feeds, and overlays were checked again after the build and passed.
- Local `nproc` reports 12. Both `make -j"$(nproc)" download` and the full
  `make -j"$(nproc)"` succeeded with all 12 cores, reusing existing build directories.
- `scripts/check-build-artifacts.py --root bin` passed: one firmware manifest and
  480 IPKs. Passwall, its Chinese translation, and shared backends are present;
  no SSR Plus+ application or language package was found.
- The firmware manifest contains Linux 6.18.67, OPKG, Docker/dockerd 29.6.1,
  Passwall 26.12.1, Sing-box 1.14.7, and Xray 26.11.9, without an APK package manager.
  The generated root filesystem contains OPKG and the dockerd/Passwall init scripts.
- Firmware: `bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`,
  approximately 263 MiB. The gzip stream is complete and expands to 4362370560 bytes.
- Profile expansion still warns that `gst1-plugins-base` depends on missing
  `libmesa`, `libwayland`, and `libgraphene`. These belong to the disabled video
  feed and did not prevent configuration or compilation.

Local logs and check output are in `tmp/upstream-sync-20261211/`. No QEMU boot or
device flashing was performed, so boot, actual DHCP leases, container egress, and
proxy forwarding were not tested. Airoha, Qualcomm, and Rockchip target builds and
hardware upgrades were also not validated. These results cover the current local
x86 build and do not replace fresh host-tool builds, other targets, or remote
GitHub Actions validation. Push and production release steps were not performed.

## 2026-12-03: Local master Synchronization and Validation

Local `master` initially pointed to `10f5f7640`. The only working-tree change was a
`.github/feed-lock.json` refresh left from 2026-11-12 09:32. It matched
`.cache/feed-sync/installed-lock.json` and all seven installed feed checkouts; its
digest was `fbdb1907…`. It was first recorded separately as `e40097eb4`. Upstream
was then merged directly into local `master` as authorized, without a candidate
branch, history rewriting, or pushing before the merge.

- Feed lock commit before the merge: `e40097eb4d8f5953f5ed334d920d52453ea9c442`.
- Fetched `upstream/master`: `cd2addbfd6380b053f1f0e7d0371bd8b644e1f08`.
- Merge base: `80122feac…`. Upstream had 86 commits and 1181 changed files since
  the previous merge, with 23050 insertions and 11778 deletions.
- Local merge commit: `dce4a4b70`, with parents `e40097eb4` and `cd2addbfd`, in that order.
- State update commit for `.github/upstream-state.json`: `261f25dfa`.

The only conflict was add/add in `package/boot/uboot-airoha`. The directory did not
exist at the merge base; the fork and upstream had independently added complete
AN7583 U-Boot patch sets. Of 34 identically named patches, 30 had identical content.
Actual conflicts were in `Makefile`, `300`, `307`, and `520`. Resolution:

- `300`, `307`, and `520` use upstream's rewritten 2026-07 series. The init.c memory
  mapping and reset synchronization changes from the fork's old `301` are already
  in upstream `300`, so `301` was removed.
- Fork-only board patches `400` Nokia Valyrian, `401` Nokia XG-040G-MD, and
  `999` Gemtek W1700K were retained.
- The Makefile uses upstream as its foundation, adding `HIDDEN:=1` and
  `DM_RNG`/`RNG_AIROHA` while retaining the fork's `UBOOT_TARGETS`, three board
  definitions, prebuilt BL2/BL31, and generation/staging of `bl2.fip` and
  `bl31-u-boot.fip`. Upstream `trusted-firmware-a-*` `DEPENDS` were not adopted
  because the fork's image rules still consume FIPs generated by the U-Boot package.
  The new upstream split ATF packages remain in the tree but were not integrated.
- `README.md` and `include/image.mk` merged automatically. The `iflag=fullblock`
  fix in `Image/pad-to` was retained alongside upstream gzip metadata and
  `FILESYSTEMS/<image>` changes.

Feeds continued to use the committed lock (`packages a25f30b`) without another
full refresh for the merge. Upstream removed core `package/libs/libdrm` and moved
it to the packages feed. The locked feed still supplies a single `libdrm 2.4.115`;
the x86 profile does not select it directly, and the build/artifacts were normal.
Profile expansion warned that `gst1-plugins-base` depends on `libmesa`,
`libwayland`, and `libgraphene`; these belong to the disabled video feed and did
not affect this build.

Feeds actually used:

| Feed | Revision |
| --- | --- |
| passwall_packages | `4dad9be70a37343ad3ef88cd3722576e8e234edf` |
| passwall_luci | `44e9a0295cd86bad7339d6a2730f72ebcde73656` |
| packages | `a25f30bbfcdd3cc130dc7dc5c35b9ed54e0155e8` |
| luci | `7f7c25ca97d31277d14d760abf37e606a3581131` |
| routing | `2d0f967bd6bd95d4c0d3c330e4713e79d75b4c54` |
| telephony | `d3bcb153813b1ff34b3dd0f1bf0dc913984f2921` |
| helloworld | `e8efa31ae45ddf217863dced9068730bf24dd37a` |

### Validation

- `python3 -B -m unittest discover -s scripts/tests -v`: 82 passed and one skipped
  (requires `OPENWRT_KCONFIG_ROOT`).
- `scripts/verify-fork-contract.py --mode source`, `--mode build --config .config`,
  and `check-build-inputs.py --goal build` passed. The feed lock digest was
  `fbdb1907…` both before and after compilation.
- `scripts/apply-profile.sh x86_64-passwall-docker --locked-feeds` succeeded, as did
  the real Kconfig profile regression using `OPENWRT_KCONFIG_ROOT`.
- `make -j12 download` and the full `make -j12` succeeded. Final configuration:
  x86_64 generic, Linux 6.18.66, a 4096 MiB ext4 root partition, SquashFS disabled.
  `luci-theme-design` is installed, with
  `luci.main.mediaurlbase=/luci-static/design`.
- `scripts/check-build-artifacts.py --root bin` passed: one x86 firmware manifest
  and 479 IPKs. Passwall, its Chinese translation, and shared backends are present;
  no SSR Plus+ application or language package was found.
- Firmware `bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`
  has SHA-256
  `769630cd1fff5cd25682cf3cd514d3e54da58548e21f337de3889aee1cd277f1`.
- QEMU/KVM with UEFI booted the image: Linux 6.18.66, writable ext4 root
  (`/dev/vda2`), LAN `192.168.5.1`, and DHCP start/limit `110/145`. After removing
  interference from QEMU user-network DHCP in an isolated netns, dnsmasq issued
  lease `192.168.5.149` from server `192.168.5.1`. `dockerd` ran, `docker0` had
  `172.17.0.1`, and a container pulled `alpine` and accessed the internet over HTTP.
  Docker still reported incomplete memory/swap/cpuset and cgroup v1 support,
  as in the previous run.
- Airoha U-Boot was validated in a separate worktree: all 43 patches (40 upstream
  and three fork board patches) applied without rejects. `an7581_gemtek_w1700k`
  produced `u-boot.bin` and `u-boot.bin.lzma`; `an7581_nokia_xg-040g-md` produced
  `bl2.fip`, `u-boot.bin.lzma`, and `u-boot.fip`. The first fresh build exposed
  incompatibility between `tools/dwarves 1.27` and host CMake 4.2 over
  `cmake_minimum_required`. A temporary `-DCMAKE_POLICY_VERSION_MINIMUM=3.5`
  was added only in the validation worktree to continue; repository commits were
  not changed. This host-tool issue is unrelated to the upstream merge, but
  affects `tools/install` in fresh workspaces and needs separate handling.

No hardware was flashed, and no Airoha, Qualcomm, or Rockchip boot/upgrade was
tested. Remote GitHub Actions deployment and production release remain unvalidated.

## 2026-11-12: Local master Synchronization and Validation

The working tree was initially clean. Local `master` matched `origin/master`.
After fetching, `upstream/master` had 11 new commits. As authorized, they were
merged directly into local `master`, without an implementation branch, history
rewriting, or pushing.

- Pre-merge `master`: `d89ff82d6cb6e7b5d477f2ad8ab661e141e13984`.
- Fetched `upstream/master`: `80122feac964889bc69b62420cedfefaaf701eb0`.
- Local merge commit: `a7e9149519a48331365df9cce676366f6b490651`.
- Git reported no text conflicts. Automatically merged configuration and local
  device paths were reviewed individually. The video feed enabled upstream in
  `feeds.conf.default` remained disabled because the current feed lock has no
  video feed. Other upstream changes were merged normally.
- Upstream updated Linux 6.18 to 6.18.62, added Linux 7.3 and an x86 testing option,
  introduced ZTE ZXSLC SR1010 / ZX279133 and NPU VLAN/SQM support, and updated
  kernel modules, AIC8800, Qualcomm NSS/ECM, and build conditions. x86 still
  defaults to 6.18; the generated configuration selected 6.18.62, not 7.3.
- Retained both Passwall feeds' ordering and package providers, the x86_64
  Passwall/Docker profile, a 4096 MiB ext4 root partition, disabled SquashFS and
  SSR Plus+, LAN `192.168.5.1`, and DHCP `110/145`. Perl overlays, feed locking,
  dockerd host-binary compilation patches, image padding/ext4 fixes, and CI
  workflows were preserved. Airoha, Qualcomm, and Rockchip device, image,
  caldata, upgrade, and kernel patch paths were retained; device inventory
  checks in the fork contract passed.
- `scripts/apply-profile.sh x86_64-passwall-docker --locked-feeds` prepared feeds
  and expanded configuration without refreshing all feeds or changing
  `.github/feed-lock.json`. Actual providers: `luci-app-passwall` from
  `passwall_luci`, `xray-core` and `sing-box` from the earlier
  `passwall_packages`, and `dockerd` from `packages`.
- After upstream added `luci-theme-design` as a default package, the locked LuCI
  feed was checked: the package exists and its Makefile adds no dependencies.
  Bootstrap and Design use different static directories. Design's first-boot
  script sets the media directory to `/luci-static/design`. Both can be installed
  together, so the upstream default was retained; QEMU boot confirmed the same
  `luci.main.mediaurlbase` value.

QEMU boot tests found Docker egress and return traffic blocked by dockerd's default
`DOCKER-USER` rule, with no explicit Docker-to-WAN forwarding in fw4. The local
early initialization script now adds `docker` to `wan` forwarding when not already
configured and adds `--match conntrack ! --ctstate RELATED,ESTABLISHED` to the WAN
blocking rule. New connections initiated from WAN remain blocked while established
responses to container egress are allowed. The fork contract checks this early
initialization behavior.

### Validation

- `python3 -B -m unittest discover -s scripts/tests -v`: 82 passed and one skipped;
  the skipped test requires `OPENWRT_KCONFIG_ROOT`. Profile preparation still ran
  real `prepare-tmpinfo` and `make defconfig` with locked feeds.
- `python3 scripts/verify-fork-contract.py`,
  `python3 scripts/verify-fork-contract.py --mode build --config .config`, and
  `python3 scripts/check-build-inputs.py --goal build --config .config` passed.
- `make -j12 download` and the full `make -j12` succeeded. After the Docker fw4 fix,
  another `make -j12` successfully regenerated firmware.
- `python3 scripts/check-build-artifacts.py --root bin` passed: one x86 manifest
  and 479 IPKs. Passwall and required shared backends were complete, without
  SSR Plus+ application or language packages.
- Final configuration: x86_64 generic, Linux 6.18.62, a 4096 MiB ext4 root
  partition, SquashFS disabled. Firmware:
  `bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`.
- QEMU/KVM with UEFI booted Linux 6.18.62 with writable ext4 root and LAN
  `192.168.5.1`. An isolated virtual LAN client requested DHCP from dnsmasq;
  the router issued `192.168.5.173` from the start/limit `110/145` pool.
  `dockerd` ran with bridge `172.17.0.1`. A container resolved DNS through its
  default resolver and accessed the internet over HTTP. This covers x86 QEMU
  networking, not physical NICs or long-term stability.
- The image contains Passwall, its Chinese translation, and its init script.
  It defaults to `enabled=0` and had no proxy nodes, so proxy forwarding was not
  tested. Docker still reports incomplete CPU, swap, and I/O cgroup limits.
  No hardware was flashed, and no Airoha, Qualcomm, Rockchip, or SR1010
  boot/upgrade was tested.

`git diff --check` reports trailing and indentation whitespace inside new or
updated upstream patches. Those patches were not rewritten, to avoid altering
patch content. Full x86 compilation, artifact checks, and QEMU boot passed.

## 2026-11-03: Local Synchronization and Validation

This run used a separate worktree, without GitHub Actions, pushing branches,
creating a PR, or changing remote rules. The source merge was fast-forwarded
into local `master`.

- Fork before synchronization: `658fd2fe481f13dc06444985a8f2e5def36a2071`.
- Upstream: `95e79ab15f865aad738dbea23bc2e06bd7cf3df8`.
- Merge commit: `d8f2c3bca4a056db5de10833e84b168f54d3e3d4`.
- Airoha AN7581 LED, network, fan, upgrade, Nokia MD DTS, and image rule
  conflicts were resolved individually. Upstream devices and PON/UBI support
  were retained, along with existing W1700K/Nokia MD features and U-Boot artifacts.
- `scripts/sync-feeds.sh` fully refreshed all seven enabled feeds and handled
  official Perl, dockerd patches, and Go requirements. All package definitions
  were updated; the profile determined the actual build packages.
- `scripts/apply-profile.sh x86_64-passwall-docker --defconfig-only` expanded
  the profile, followed by `make -j"$(nproc)" download` and `make -j"$(nproc)"`.
  The full build succeeded using all available logical cores.
- Of 82 regression tests, two were skipped and the rest passed. Feed lock,
  fork contract, firmware manifest/IPK inventory, and artifact SHA-256 checks
  passed before and after the build. Four related Airoha DTS files passed
  preprocessing and dtc compilation, but full device builds and hardware tests
  were not performed.
- x86 firmware: `bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`,
  SHA-256 `bc006f259451f1b613e8f56a3b4d86f53021218c52f26741e9facce4485c9328`.
  The gzip stream is complete and has the expected appended OpenWrt signing metadata.

Feed revisions used for the build:

| Feed | Revision |
| --- | --- |
| passwall_packages | `da712cf06cf4e6fd39e147fb36e6ec936003fcc9` |
| passwall_luci | `cde9833e1e4361953e6b48ce3f9ae158d37cf268` |
| packages | `2c49f07441cd0f42e9bd9dd3d2598e5050b56274` |
| luci | `f4c14a85d6daba73e158482167df26b85c26261a` |
| routing | `2d0f967bd6bd95d4c0d3c330e4713e79d75b4c54` |
| telephony | `d3bcb153813b1ff34b3dd0f1bf0dc913984f2921` |
| helloworld | `04fe559424048d44aaf7c53f3b3c9a775c513a3b` |

The build lock, final configuration, and logs are in `.cache/local-build/` in the
build worktree. At the maintainer's request, subsequent commit `068bccb2a` was
removed from `master`, reverting its lock/state updates and separate local build
document. The lock/state on `master` therefore retain the pre-merge records and
cannot reproduce the package versions from this full refresh; use the actual
build lock above.

After upgrading, the user performed a short SSH check: Linux 6.18.60, ext4 root,
IPv4 LAN/WAN, DNS, Passwall rules, and public HTTPS access worked. All existing
Docker containers ran without restarts or OOM, and containers with health checks
were healthy. Incomplete Docker CPU/I/O/swap limits, a boot-disk backup GPT location
warning, duplicate `/boot` mounts, WAN6 without a valid address, and high Docker
data-disk usage were observed but not changed. LuCI returned a login page;
post-login operations were not tested. These results do not establish long-term stability.

## Historical Baseline Review (2026-10-14)

The design baseline was `8ea4ab1af9c40e5e68bfab5bc89f4c7cf71feb1e`. A read-only
remote review on 2026-10-14 produced the following values. These SHAs describe the
validated initialization state, not hard-coded targets for later runs. Each run
reads the current default branches of the fork and upstream and pins full commit SHAs.

| Item | Reviewed value |
| --- | --- |
| Fork default branch | `master`, `2abb33d9b48e615081b64b35ef2b4f78b68bd6f2` |
| Upstream | `coolsnowwolf/lede:master`, `dcafc376a688efb0887b661b3a98a4c41a725984` |
| Unique merge base | `241650a12c1121c76ba6e82567f3cbd81e368d3d` |
| Commit counts in `B...U` | Fork 67, upstream 42; fork history includes imports and does not represent independent customization patches |
| Effective tree difference `M→B` | 126 files, including packages, targets, scripts, and build configuration |
| Conflict | `Device/EmmcImage` in `target/linux/qualcommax/image/ipq60xx.mk` |
| Remote rules | Default branch `master`; no classic protection and an empty ruleset list at that time |
| Merge methods | Merge, squash, and rebase were allowed; deployment still requires merge-only configuration |
| Actions settings | Repository token defaults were write; workflow jobs declare scoped permissions |

`.github/upstream-state.json` initially records the confirmed common history point
`M` and reviewed fork base `B`. Once a candidate is merged, its configuration commit
updates state. Synchronization still verifies that the previous upstream SHA and
fork base are ancestors of the new history and requires exactly one merge base.
Rewritten or regressed history and multiple merge bases stop the process with a
`history_review_required` report.

The 2026-10-14 EmmcImage conflict report includes blob IDs for the merge base, fork
base, and upstream. The fork template declares only `factory.bin`, uses 6144k
padding, and retains sysupgrade rules. Upstream added `recovery.bin` while migrating
Qualcomm DTS files. Resolution must retain the upstream DTS migration and other
device changes, then review the template against actual image paths. Whole-file
ours/theirs resolution is prohibited. Devices include AnySafe E1, ZN M2, JDCloud
RE-CS-02/07 and RE-SS-01, Link NN6000 v1/v2, Philips LY1800, and Redmi AX5 JDCloud.

## Implemented Behavior

### State, Candidates, and History

- `scripts/upstream-sync.py` pins `B`, `U`, and `W` for each run and validates the
  upstream repository/branch, monotonic history, and unique merge base. Reports
  contain file counts, insertions, deletions, and paths for `M→B`, `M→U`, `B→C`,
  and `U→C`. Conflict reports include three-side blob IDs and reproduction commands.
- If `U` is already an ancestor of `B`, the result is `no_updates`; no branch is
  pushed, PR opened, or build started.
- A clean merge produces a two-commit candidate: a merge with parents `B`,`U`,
  followed by state, feed lock, and candidate manifest changes. Manually resolved
  conflicts are registered by `register`, which validates the same parent chain.
- Branches and `sync_id` use `B12-U12-W12`:
  `sync/upstream-<B12>-<U12>-w<W12>`. Manifests retain full SHAs. Abbreviation
  collisions or mismatched existing candidate identities stop processing and
  preserve the existing branch without overwriting or force-pushing it.
- The controller first finds the sole open `sync/upstream-*` PR and reads its
  pinned `B/U/W` from the manifest. Without a candidate, `candidate_branch` names
  only the planned branch. `candidate_ref` is populated and passed to preparation
  only after `ls-remote` confirms it and fetching succeeds. `register` also
  requires this fetched reference. Even if `U` advances, the existing candidate
  identity can still be reported, validated, and retried without opening another
  PR. If default-branch `B` advances, the candidate becomes `candidate_expired`.
  Only non-report, non-dry-run prepare/register sets the old `C`'s
  `upstream/ready` to failure. Report/dry-run only produce local reports and
  Actions artifacts, without changing statuses, branches, tags, PRs, dispatches,
  or releases. Expired candidates' build and manual evidence become invalid.
  After closing an expired PR, maintainers must explicitly run `prepare` again
  to prepare its replacement.
- `report` does not refresh the lock; `prepare` reuses an existing candidate's
  lock. New candidates generate it only on first preparation, and manual
  `register` only on first registration. Retries do not follow feed tips.
- Modified candidates are validated again at their actual HEAD. An advanced `B`
  requires a new candidate; old state cannot be reused. Duplicate triggers reuse
  an active build with the same identity, or an existing success with unexpired
  artifacts. A completed build without reusable results requires explicit
  `retry_build`. Before dispatching a new build, the controller sets
  `upstream/ready` to pending so an old success cannot permit merging during a
  retry or after artifact expiration.
- With no schedule, the controller only pushes candidate branches, opens draft
  PRs, and dispatches builds from non-dry-run manual `workflow_dispatch` runs.
  It never writes `master` or force-pushes candidates.

The separate-directory procedure below applies only to manual `register` conflict
resolution in the automated candidate workflow. It does not apply to the clean
local `master` merge described above; no candidate branch was pushed for that run.

For manual conflict resolution, pin `B/U` in a separate directory, create the merge
with `B` as first parent, and review each conflict hunk:

```sh
B=YOUR_FULL_BASE_SHA
U=YOUR_FULL_UPSTREAM_SHA
W=YOUR_FULL_WORKFLOW_SHA
CANDIDATE_BRANCH="sync/upstream-${B:0:12}-${U:0:12}-w${W:0:12}"
git checkout --detach "$B"
git merge --no-commit --no-ff "$U"
# Review and edit conflicts manually; do not take whole files as ours/theirs
git add path/to/reviewed-file
git commit -m "Merge upstream candidate"
git push origin "HEAD:refs/heads/$CANDIDATE_BRANCH"
```

Then manually start `Sync-Upstream` from the default branch, select `register`,
and supply the candidate branch. The program validates merge parents and file
state and creates the lock/state/manifest registration commit. The controller
still manages the candidate PR and build.

### Fork Contract and Feature Boundaries

`.github/fork-contract.yml` and `scripts/verify-fork-contract.py` check:

- Passwall feed ordering, the LuCI branch, and installed provider symlinks.
- Whether every x86 profile diffconfig value survives in the actual `.config`.
  Missing target selections or forbidden `trojan-plus`, `luci-app-ssr-plus`, or
  `luci-i18n-ssr-plus-zh-cn` selections set to y/m fail. Disabled package symbols
  omitted by Kconfig because dependencies are off are treated as disabled;
  global build options must remain explicit. Positive Passwall, Docker, and
  shared backend selections must remain present.
- Required target, Passwall/transproxy, Docker, firewall, proxy, and storage
  selections fixed by the contract itself. Both the candidate profile and
  generated `.config` are compared with the trusted contract; deleting a
  selection from both still fails. Configuration migrations require review
  and an explicit contract update first.
- LAN default `192.168.5.1` and DHCP start/limit `110/145`.
- Locked official Perl overlay and dockerd patch digests.
- Airoha, Qualcomm, and Rockchip device paths/key fields, AN7583
  `CONFIG_CRYPTO_HW`, and the Qualcomm EmmcImage/device inventory.
- Candidate workflows retain read-only, artifact-only builds, explicit source
  checks, and a separate default-branch publisher. Controller pushes must target
  candidate branches only. Changes to release permission boundaries or master
  write paths fail.

The contract supplies automated safeguards; it does not replace manual semantic
review of the 126 effective tree differences from the design review. Imported
device features must be preserved. Existing upstream defects remain tracked under
the repository's established scope; synchronization does not add driver
workarounds or upgrade kernel/backport patches. x86 CI cannot establish correctness
of device images, upgrades, calibration, or hardware networking.

### Feed Locks and Build Inputs

`.github/feed-lock.json` records each enabled feed's URL, configured branch,
ordering, and full SHA. It also pins the official Perl revision, directory tree,
and content digest, plus the dockerd patch SHA-256. Candidate manifests store the
lock digest. `scripts/feed-lock.py` can create, materialize, validate, and calculate
digests for locks.

`scripts/sync-feeds.sh` resolves all enabled feed SHAs, then performs installation,
Perl/Docker overlays, index generation, and Xray/Sing-Box Go requirement checks in
a separate temporary source directory. Source archives must pass the feed's
`PKG_HASH`. Full synchronization records source and `go.mod` digests and minimum
Go versions in `go_packages`. Only complete success replaces installed feeds,
package links, and the lock; failed promotion rolls back. Previous feeds, links,
and locks remain in `.cache/feed-sync/backups/`.

`scripts/sync-feeds.sh --locked` uses the same process but consumes the existing
lock without refreshing remote branches or changing it. Both modes reject an
existing `feeds.conf`, user commits, and staged/unstaged/untracked edits. Only
automatic Perl/Docker overlays matching known digests are allowed. Legacy Perl
overlays can be recognized from the official cache's committed tree digest. Every
feed working tree is checked. `apply-profile.sh --locked-feeds` installs locked
inputs before expanding the profile.

The default `apply-profile.sh` options fully refresh feeds and the lock, actively
selecting new versions. To build a committed lock, explicitly use
`scripts/apply-profile.sh x86_64-passwall-docker --locked-feeds`; do not refresh all
feeds merely to bypass a build problem. Full refreshes are for reviewing and
selecting feed updates. Failed synchronization or selective maintenance blocks
subsequent builds until a full synchronization or locked installation succeeds.
Before compilation, check source Go requirements and that the existing OpenWrt
Go compiler matches the feed version. The golang/host clean/compile rebuild
paths remain usable. `make` retries reuse installed inputs without refreshing
feeds or the lock.

Builds check the lock and fork contract at their start and end. Artifacts contain
the lock, actual feed revisions, `.config`, diffconfig, package manifests,
buildinfo, checksums, contract results, and `sync-validation.json`. A separate small
artifact contains only validation JSON and the lock for status aggregation;
the aggregator does not download or extract the large firmware bundle. This pins
source inputs without promising byte-for-byte reproducibility of toolchain
environments or every downloaded source. Both the large build artifact and small
validation artifact must remain valid; expiration of either blocks readiness.

#### SSR Plus+ Exclusion in the Passwall Profile

Upstream commit `58dd9b9cb` (2026-08-31) enabled the `helloworld` feed; fork commit
`f7b903cf4` (2026-09-10) merged it. `include/target.mk` has long included
`luci-app-ssr-plus` in the default LuCI package list. The x86 Passwall profile did
not originally disable it explicitly, so `make defconfig` selected the application
and its available Chinese translation alongside Passwall.

The profile now explicitly disables `luci-app-ssr-plus` and
`luci-i18n-ssr-plus-zh-cn`. `helloworld` remains enabled because the profile uses
shared packages from it. `shadowsocksr-libev-ssr-local` and
`shadowsocksr-libev-ssr-redir` are also required Passwall backends and must not be
removed based on their names. The fork contract prohibits the SSR Plus+ application
in both profile and generated configuration, while allowing Kconfig to omit the
language symbol when its dependencies are off.

Before packaging, `scripts/check-build-artifacts.py` checks each firmware manifest
and the IPK collection for upload. It rejects `luci-app-ssr-plus` and all
`luci-i18n-ssr-plus-*` packages and confirms that Passwall, its Chinese translation,
and the contract's Shadowsocks/SSR, Xray, Sing-box, and other shared backends are
present in both manifests and IPKs. CI scans `bin/` before packaging and checks
the combined manifests and package archives again before release. Local commands:

```sh
python3 scripts/check-build-artifacts.py --root bin
python3 scripts/check-build-artifacts.py --release-assets release-assets
```

### Actions Versions and Asynchronous Results

`Sync-Upstream` only permits `workflow_dispatch`. It records the trusted controller
SHA `W` in the fixed tag `ci/sync-control-<W12>` and explicitly dispatches
`openwrt-ci.yml`, passing candidate `C`, `B/U/M`, the lock digest, and `sync_id`.
The code pins REST API version `2026-03-10`, requires `workflow_run_id` in the
dispatch response, and then checks workflow ID, event, tag ref, head SHA, run
title, source SHA, and attempt. Missing IDs, identity mismatches, wrong attempts,
and duplicate active runs never fall back to searching for the "latest run".

Candidate `pull_request` preview builds are skipped and do not write
`upstream/ready`. Ordinary PRs are also not built directly by workflows supplied
by the PR: `pr-build-dispatch.yml` runs at the trusted base version through
`pull_request_target`, reads exact PR head/base/merge SHAs, and never checks out or
executes PR code. It validates the current PR and default branch, then dispatches
a read-only build at `ci/sync-control-<W12>`. The build uses the PR merge SHA and
a contents-read-only GITHUB_TOKEN. A PR cannot change the pinned controller by
modifying or removing steps from its build workflow.

The PR aggregator also reads the `.github/workflows/openwrt-ci.yml` blobs at the
base and merge commits through GitHub API and requires them to be identical.
The PR merge parents must be exactly `[base, head]`. Artifact workflow SHA must
equal the PR base SHA; dispatch ref/head SHA must refer to the same `W`. Metadata
PR number/head/base/merge SHAs must match the current GitHub PR. Workflow IDs,
job names, self-reported artifact values, or a PR's `github.workflow_sha` alone
cannot establish trust. Candidate PRs likewise accept only explicitly dispatched
builds from the fixed controller. Their `upstream/ready` is written on the actual
candidate HEAD.

`sync-result.yml` runs the trusted aggregator from the default branch on
`workflow_run: completed` and PR comment changes. It reads jobs and artifacts for
the exact run/attempt and validates candidate HEAD, PR head/base/merge SHAs,
current default branch, candidate manifest, feed lock, and actual feed revisions.
Both `validate_source` and `build_openwrt` must succeed. Skipped/failed jobs,
run/attempt mismatches, absent/expired artifacts, changed candidates, or an advanced
default branch cannot pass. The aggregator runs only in the current default-branch
workflow, and its status-writing token is never used to execute PR code.

Pinned `B/U/C` differences, or exact base/merge differences for ordinary PRs,
are passed to `scripts/platform_impact.py` to produce required platform checks.
Qualcomm IPQ60xx requires `image_build`, `dts_review`, and `upgrade_review`;
Airoha AN758x requires `image_build`, `upgrade_review`, and `device_review`;
Rockchip RK3568 requires `target_build` and `sgmii_qsgmii_review`. Shared
kernel/target/toolchain paths affect every platform. Successful `validate_source`
and x86 builds do not replace these checks.

Each evidence item is bound to the current candidate SHA through an
`upstream-sync-evidence` JSON marker in a PR comment. It must be submitted by
someone other than the PR author whose latest review of the current head SHA
is APPROVED. Evidence includes a result, HTTPS URL, and SHA-256. Missing evidence
keeps readiness pending; failed evidence causes failure. Old evidence cannot be
reused after candidate SHA or PR head changes. Editing or deleting a comment
triggers aggregation again. The aggregator validates URL and digest format but
does not download evidence files; reviewers still assess their content. Submit
an APPROVED review of the current HEAD first, then publish or edit the evidence
comment to trigger trusted aggregation. Every comment recalculation first sets
the current status to pending, so API/evidence read failures cannot leave stale
success. Example:

```text
<!-- upstream-sync-evidence:{"candidate_sha":"<full SHA>","platform":"qualcomm_ipq60xx","check":"image_build","result":"pass","evidence_url":"https://example.invalid/evidence","sha256":"<64 hex SHA-256>"} -->
```

Candidate PR lookup uses REST `GET /repos/{owner}/{repo}/pulls` with a URL-encoded
`head=owner:branch` filter, not `owner/repo:branch`. The sole result must have
`head.ref` equal to the full `sync/<sync_id>`, `head.repo.full_name` equal to the
current repository, and a full 40-character `head.sha` equal to the source SHA in
the controller run-name. The aggregator then checks PR base against manifest
`B`, full manifest `B/U/W`, and the exact run-name. Fork PRs, incorrect or shortened
SHAs, duplicate PRs, and ambiguous titles cannot be treated as candidates. Comment
aggregation uses the same branch, repository, SHA, manifest, and run-name rules;
missing platform evidence keeps the status pending.

Success/failure/pending is written to `upstream/ready` on the actual candidate
commit or ordinary PR merge commit. Ordinary PRs need not update upstream state.
Attempts for the same run are aggregated serially. If an old attempt's webhook
arrives after a newer attempt, it is ignored as neutral and does not write status.
If a newer independent run exists for the same candidate or PR, an old run is
likewise ignored as neutral so a late webhook cannot overwrite newer results.

The selected official workflow dispatch REST API version `2026-03-10` returns
`workflow_run_id` in HTTP 200 JSON. The code no longer supports the old empty 204
response by looking for the latest run. This is the version contract confirmed
from REST documentation, not an unvalidated behavioral assumption.

### Build and Release Separation

`validate_source` and `build_openwrt` in `.github/workflows/openwrt-ci.yml` have
read-only permissions. Checkout disables persistent credentials, and builds only
upload artifacts retained for 14 days. Candidate artifacts never enter the publisher.

The separate `publish_release` job can run only through `workflow_dispatch` on the
default branch without `sync_id`. It downloads artifacts from that run, verifies
that source SHA matches the dispatch SHA and freshly read default-branch HEAD,
and checks workflow/source/run/attempt/profile/lock metadata and checksums before
writing history/latest releases. Publication is rejected if the default branch
advances beyond the built SHA.

## Local Validation

Regression tests use temporary Git repositories and mocked GitHub CLI/API calls.
They cover no updates, normal merges, three-side EmmcImage conflicts, upstream
history rewriting, multiple merge bases, candidate modification, base advancement,
manual conflict registration and reuse, staged/unstaged/untracked feed and overlay
drift, required selections removed from both profile and generated configuration,
replaced/deleted PR workflow blobs, arbitrary `W`/forged metadata, missing platform
evidence, changed candidate SHAs, incorrect runs/attempts, skipped jobs, expired
artifacts, backticks/dollar signs/newlines in release notes, and release write
permission separation. SSR Plus+ regressions also cover y/m re-enabling in the
profile/`.config`, omitted language symbols with disabled dependencies, missing
Passwall/shared backends, and forbidden manifest/IPK packages. Real Kconfig
expansion uses `scripts/apply-profile.sh x86_64-passwall-docker --defconfig-only`.
After expansion, SSR Plus+ should be unselected while
`CONFIG_DEFAULT_luci-app-ssr-plus=y` remains present.

Run:

```sh
python3 -B -m unittest discover -s scripts/tests -v
```

The tests do not access GitHub, push, build firmware, or install real feeds.
Before deployment, manually validate GitHub `pull_request_target`,
`workflow_dispatch`, `workflow_run`, and `issue_comment` payloads, status display
on PR pages, review policy, and actual artifact downloads/API permissions.

## Deployment Steps

### 1. Deploy the Implementation and Configure Repository Permissions

This is the permission review for the first deployment of automation to GitHub's
default branch. Workflows and helpers are already on local `master`; the
2026-11-12 upstream merge was performed directly on local `master` as authorized
and was not pushed. Actual Actions triggers, permissions, and remote publication
still require separate validation.

In Settings → Actions → General:

1. Set the repository-wide `GITHUB_TOKEN` default to **read repository contents**.
   Jobs that need writes declare their minimum required permissions explicitly.
2. Allow the actions actually used here: `actions/checkout@v7`,
   `actions/upload-artifact@v7`, and `actions/download-artifact@v7`. Do not add a
   PAT or long-lived credential for this workflow.
3. Ensure maintainers can run Actions. `Sync-Upstream` needs candidate branch
   writes, draft PR creation/updates, fixed `ci/sync-control-*` tag creation,
   dispatch, and candidate pending statuses. `PR-Build-Dispatch` needs PR reads,
   fixed tag creation, dispatch, and PR pending statuses. `Sync-Result` needs
   actions/artifact and PR/review/comment reads plus commit status writes.
   `OpenWrt-CI` build jobs only need contents read; only the separate publisher
   has release/write permissions. PR builds must not use a write-enabled token.
4. Configure a tag ruleset for `ci/sync-control-*` prohibiting updates and deletion
   while allowing controllers to create new tags; restrict administrator bypass.
   The program rejects existing tags pointing to another `W`; the ruleset prevents
   tags from being retargeted after creation.

### 2. Manual Reports and Candidate Trial Runs

1. Manually run `Sync-Upstream` in `report` mode from `master` with `dry_run`
   enabled. Inspect current `B/U/M`, the unique merge base, four effective
   differences, candidate branch identity, and conflict blob IDs.
2. Run `prepare` with `dry_run` enabled. Inspect the candidate tree, fork contract,
   and new lock. This creates local objects and reports on the runner without
   pushing, creating a PR, or dispatching a build.
3. For the known EmmcImage text conflict in the historical candidate, complete the
   pinned `B/U` merge and platform review described above, then run `register`.
   Inspect the registration report and the draft PR's `B/U/C/W/L`.
4. Confirm candidate PR HEAD equals reported `C`, the run uses the fixed `W`
   controller tag, and metadata run ID/attempt, source SHA, and lock digest match
   the candidate. Direct `pull_request` previews do not count toward readiness;
   wait for the explicit dispatch build from the fixed controller. For each
   platform check, submit an APPROVED review of current HEAD first, then post
   evidence bound to `C` and confirm `upstream/ready` leaves pending.
5. If the build fails or artifacts expire, review the cause and rerun the
   controller with `retry_build` enabled. A successful build with matching
   identity and unexpired artifacts is reused idempotently.

### 3. Validate Affected Platforms and Configure master Rules

The first remote automated candidate build and platform evidence flow remain
unvalidated. The 2026-11-12 local full x86 build and QEMU results above do not
replace GitHub Actions or the following device checks:

- Qualcomm IPQ60xx: factory/sysupgrade artifacts, DTS, caldata, and upgrade paths
  for the nine device types above. Check EmmcImage's 6144k padding and image
  declarations per device. Test recovery/flashing and sysupgrade on hardware
  when available.
- Airoha AN7581 Gemtek W1700K and Nokia XG-040G-MD: UBI images, bootloader, fan
  service, and upgrades. Confirm AN7583 `CONFIG_CRYPTO_HW=y`. Test boot/upgrades
  on hardware where needed.
- Rockchip RK3568 ROCK 3B: application of the 6.18 SGMII/QSGMII patch and relevant
  target compilation. Test Ethernet and boot on hardware when available.

After validating trusted dispatch for ordinary PRs, PR-page `upstream/ready`,
platform evidence, and explicit candidate PR dispatch, configure `master` rules:
require PRs and `upstream/ready`, require branches to be up to date, prohibit
direct/force pushes, and restrict administrator bypass. Synchronization candidates
need human review, renewed after HEAD changes. Allow merge commits only; disable
squash/rebase to preserve upstream merge parents. If there are too few maintainers
to satisfy GitHub's review count, assign another reviewer or document the rule
exception before allowing candidate merges.

### 4. Merge and Publish a Production Release

Once candidate `upstream/ready` and platform reviews pass, confirm the PR base
still equals reported `B` and HEAD equals validated `C`. Merge using **Create a
merge commit**. Do not squash/rebase. Verify that upstream `U` remains an ancestor
of `master` and record the actual default-branch merge SHA `R`.

Manually run production `OpenWrt-CI` from `master`, explicitly setting source SHA
to `R` and omitting `sync_id`:

```sh
R=YOUR_FULL_COMMIT_SHA
gh workflow run openwrt-ci.yml --ref master \
  -f source_sha="$R" \
  -f build_reason=upstream-sync-release
```

Only a successful build while the actual default branch still points to `R` may
publish. If the branch advances, retain the artifact and rebuild the current
default-branch SHA.

### 5. Enable Scheduling Later

Complete at least one manual candidate preparation, build, required status,
human merge, and production release cycle first. Then separately review a commit
that only adds scheduling. For example, retain `workflow_dispatch` in
`.github/workflows/sync-upstream.yml` and add:

```yaml
  schedule:
    - cron: "17 3 * * *"
```

This UTC time is only an example for maintainers. Scheduled runs use the same
candidate preparation/controller and never update master directly; at most they
reuse one candidate with an exactly matching identity. Confirm branch rules,
permissions, artifact retention, and notification ownership before merging the
schedule change. Keep `retry_build` disabled by default; failed/expired candidates
require an explicit retry after manual assessment.

## Technical References

- GitHub Actions contexts, `workflow_dispatch`, and `workflow_run`:
  [Contexts](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts),
  [Events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows).
- GitHub `pull_request_target` security guidance (never check out or execute
  untrusted PR content):
  https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target
- Actions REST workflow runs API (exact run ID/attempt) and dispatch:
  https://docs.github.com/en/rest/actions/workflow-runs
  https://docs.github.com/en/rest/actions/workflows
- GitHub CLI `gh pr list --json` fields (candidate discovery reads
  `headRepository` to exclude fork PRs):
  https://cli.github.com/manual/gh_pr_list
- GitHub REST PR listing uses `owner:branch` for `head` and returns `head.ref`,
  `head.sha`, and `head.repo`:
  https://docs.github.com/en/rest/pulls/pulls#list-pull-requests
- Workflow dispatch REST API:
  [Create a workflow dispatch event](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event).
  Context7 checked the API and Actions semantics. Tavily reviewed the official
  REST documentation on 2026-10-14; dispatch API version `2026-03-10` includes
  `workflow_run_id` in its response.
- REST API change notes:
  https://docs.github.com/en/rest/about-the-rest-api/breaking-changes
- GITHUB_TOKEN event-trigger restrictions:
  [Automatic token authentication](https://docs.github.com/en/actions/security-for-github-actions/security-guides/automatic-token-authentication).
- Required status checks and branch protection:
  [Protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches).
- Actions versions: existing checkout v7 and artifact v7 are retained; actions
  were not upgraded as part of synchronization.
