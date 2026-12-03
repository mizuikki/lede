# 上游同步实施与部署

本仓库已实现上游候选同步流程，只允许人工 `workflow_dispatch` 启动，没有配置
`schedule`。截至 2026-12-03，自动化工作流的 GitHub 端部署和正式发布流程仍待
单独验证。下列历史条目不代表当前 feeds 锁或当前构建状态。

## 2026-12-03 本地 master 同步与验证

本次开始时本地 `master` 为 `10f5f7640`，工作区只有一个 2026-11-12 09:32 遗留的
`.github/feed-lock.json` 刷新。该锁与 `.cache/feed-sync/installed-lock.json`
及 7 个已安装 feed 检出完全一致，锁摘要为 `fbdb1907…`。先把它作为独立提交
`e40097eb4` 记录，再按授权直接在本地 `master` 合入上游，不创建候选分支、
不重写历史，也没有在合并前推送远端。

- 合并前 feed 锁提交：`e40097eb4d8f5953f5ed334d920d52453ea9c442`。
- fetch 后 `upstream/master`：`cd2addbfd6380b053f1f0e7d0371bd8b644e1f08`。
- merge-base：`80122feac…`。上游自上次合并后共 86 个提交、1181 个文件、
  23050 行新增、11778 行删除。
- 本地 merge 提交：`dce4a4b70`，父提交依次为 `e40097eb4`、`cd2addbfd`。
- `.github/upstream-state.json` 记录提交：`261f25dfa`。

冲突只有 `package/boot/uboot-airoha` 的 add/add：该目录在 merge-base 中不存在，
fork 与上游各自新增了整套 AN7583 U-Boot 补丁。34 个同名补丁中 30 个内容完全
相同，实际冲突为 `Makefile`、`300`、`307`、`520` 四项。处理方式：

- `300`、`307`、`520` 采用上游 2026-07 重写系列；fork 旧 `301` 中的 init.c
  内存映射与复位同步改动已包含在上游 `300` 中，因此删除 `301`。
- 保留 fork 独有的 `400` Nokia Valyrian、`401` Nokia XG-040G-MD、
  `999` Gemtek W1700K 板级补丁。
- `Makefile` 以上游为骨架，加入 `HIDDEN:=1` 与 `DM_RNG`/`RNG_AIROHA`，同时
  保留 fork 的 `UBOOT_TARGETS`、三个板级定义、预置 BL2/BL31 以及
  `bl2.fip`/`bl31-u-boot.fip` 的生成与暂存流程。未采用上游的
  `trusted-firmware-a-*` `DEPENDS`，因为 fork 的镜像规则仍消费 uboot 包生成的
  FIP；上游新增的 ATF 拆分包保留在树中，本次未接入。
- `README.md` 与 `include/image.mk` 自动合并；`Image/pad-to` 的
  `iflag=fullblock` 修复保留，同时纳入上游 gzip 元数据与
  `FILESYSTEMS/<image>` 改动。

feeds 策略：继续使用已提交锁（`packages a25f30b`），没有为合并再次全量刷新。
上游删除了核心 `package/libs/libdrm`，改由 packages feed 提供；锁定 feed 仍是
单一 `libdrm 2.4.115`，x86 profile 未直接选中 libdrm，构建与产物正常。profile
展开时出现 `gst1-plugins-base` 依赖 `libmesa`、`libwayland`、`libgraphene`
的警告，这些包属于保持关闭的 video feed，不影响本次构建。

本次实际使用的 feed：

| Feed | Revision |
| --- | --- |
| passwall_packages | `4dad9be70a37343ad3ef88cd3722576e8e234edf` |
| passwall_luci | `44e9a0295cd86bad7339d6a2730f72ebcde73656` |
| packages | `a25f30bbfcdd3cc130dc7dc5c35b9ed54e0155e8` |
| luci | `7f7c25ca97d31277d14d760abf37e606a3581131` |
| routing | `2d0f967bd6bd95d4c0d3c330e4713e79d75b4c54` |
| telephony | `d3bcb153813b1ff34b3dd0f1bf0dc913984f2921` |
| helloworld | `e8efa31ae45ddf217863dced9068730bf24dd37a` |

### 本次验证

- `python3 -B -m unittest discover -s scripts/tests -v`：82 项通过，1 项跳过
  （需要 `OPENWRT_KCONFIG_ROOT`）。
- `scripts/verify-fork-contract.py --mode source`、`--mode build --config .config`
  通过；`check-build-inputs.py --goal build` 通过；构建前后 feed 锁摘要均为
  `fbdb1907…`。
- `scripts/apply-profile.sh x86_64-passwall-docker --locked-feeds` 成功；在
  `OPENWRT_KCONFIG_ROOT` 下运行的真实 Kconfig profile 回归通过。
- `make -j12 download` 与完整 `make -j12` 成功。最终配置为 x86_64 generic、
  Linux 6.18.66、ext4 根分区 4096 MiB、SquashFS 关闭；`luci-theme-design`
  已安装，`luci.main.mediaurlbase=/luci-static/design`。
- `scripts/check-build-artifacts.py --root bin` 通过：1 个 x86 固件 manifest、
  479 个 IPK；Passwall、中文包和共享后端齐全，未发现 SSR Plus+ 应用或语言包。
- 固件 `bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`
  的 SHA-256 为
  `769630cd1fff5cd25682cf3cd514d3e54da58548e21f337de3889aee1cd277f1`。
- QEMU/KVM + UEFI 启动该镜像：内核 6.18.66，根为可写 ext4（`/dev/vda2`），
  LAN `192.168.5.1`，DHCP start/limit `110/145`。在隔离 netns 中移除 QEMU
  用户网络的 DHCP 干扰后，dnsmasq 实际发放租约 `192.168.5.149`（服务器
  `192.168.5.1`）。`dockerd` 运行，`docker0` 为 `172.17.0.1`，容器成功拉取
  `alpine` 并通过 HTTP 访问外网。Docker 仍报告 memory/swap/cpuset 与 cgroup v1
  限制不完整，与上次一致。
- Airoha U-Boot 在独立 worktree 中验证：43 个补丁（40 个上游 + 3 个 fork 板级）
  全部应用且无 reject；`an7581_gemtek_w1700k` 编译出 `u-boot.bin` 与
  `u-boot.bin.lzma`，`an7581_nokia_xg-040g-md` 编译出 `bl2.fip`、
  `u-boot.bin.lzma` 与 `u-boot.fip`。首次全新构建暴露 `tools/dwarves 1.27` 与
  主机 CMake 4.2 的 `cmake_minimum_required` 不兼容；仅在验证 worktree 中临时
  加入 `-DCMAKE_POLICY_VERSION_MINIMUM=3.5` 后继续，没有修改本仓库提交内容。
  该工具问题与本次上游合并无直接关系，但会影响任何全新工作区的
  `tools/install`，需要单独处理。

本次未刷写真实设备，未执行 Airoha、Qualcomm、Rockchip 的启动或升级验证；
GitHub Actions 的远端部署和正式发布流程仍未验证。

## 2026-11-12 本地 master 同步与验证

本次开始时工作区干净，当前分支为本地 `master`，与 `origin/master` 对齐。fetch
后 `upstream/master` 实际有 11 个新提交。按本次授权直接在本地 `master` 合入，
不创建实施分支、不重写历史，也没有推送远端。

- 合并前 `master`：`d89ff82d6cb6e7b5d477f2ad8ab661e141e13984`。
- fetch 后 `upstream/master`：`80122feac964889bc69b62420cedfefaaf701eb0`。
- 本地 merge 提交：`a7e9149519a48331365df9cce676366f6b490651`。
- Git 没有报告文本冲突。逐项检查自动合并后的配置和本地设备路径；上游在
  `feeds.conf.default` 启用的 video feed 被保留为关闭，因为当前 feed lock 没有
  video feed。其余上游改动正常合入。
- 上游更新 Linux 6.18 至 6.18.62，加入 Linux 7.3 支持和 x86 7.3 测试选项，
  新增 ZTE ZXSLC SR1010 / ZX279133 平台、NPU VLAN/SQM 支持，并更新内核模块、
  AIC8800、Qualcomm NSS/ECM 与构建条件。x86 仍以 6.18 为默认内核；本次生成配置
  选择 6.18.62，没有切换至 7.3。
- 保留 Passwall 两个 feed 的顺序和包来源、x86_64 Passwall + Docker profile、
  4096 MiB ext4 根分区、关闭 SquashFS 与 SSR Plus+、LAN `192.168.5.1` 及
  DHCP `110/145`。Perl 覆盖、feed 锁定流程、dockerd host-binary 编译补丁、镜像
  填充/ext4 修复及 CI 工作流均保留。Airoha、Qualcomm 和 Rockchip 的设备、镜像、
  caldata、升级与内核补丁路径也保留；fork contract 中的设备清单检查通过。
- 使用 `scripts/apply-profile.sh x86_64-passwall-docker --locked-feeds` 准备 feed
  和展开配置。没有刷新全部 feed，也没有修改 `.github/feed-lock.json`。实际包来源
  为：`luci-app-passwall` 来自 `passwall_luci`，`xray-core` 与 `sing-box` 来自排在
  更前面的 `passwall_packages`，`dockerd` 来自 `packages`。
- 上游新增 `luci-theme-design` 默认包后，检查了锁定的 LuCI feed：它确实包含该
  包；Makefile 没有额外依赖。Bootstrap 与 Design 使用不同静态资源目录，Design
  的首次启动脚本将默认媒体目录设为 `/luci-static/design`。两者可同时安装，本次
  保留上游默认启用；QEMU 启动后的 `luci.main.mediaurlbase` 也为该路径。

QEMU 启动测试发现 Docker 出站流量被 `dockerd` 默认 `DOCKER-USER` 规则连同回包
一起拦截，且 fw4 没有 Docker 到 WAN 的显式转发。本地早期初始化脚本现在在用户尚
未设置这些项时，添加 `docker` 到 `wan` 的 fw4 转发，并为 WAN 阻断规则设置
`--match conntrack ! --ctstate RELATED,ESTABLISHED`。这继续拒绝 WAN 发起的新连接，
同时允许容器出站连接的已建立回包。现有 fork contract 增加了对此早期初始化行为
的检查。

### 本次验证

- `python3 -B -m unittest discover -s scripts/tests -v`：82 项通过，1 项跳过；
  跳过项需要 `OPENWRT_KCONFIG_ROOT`。profile 仍通过锁定 feed 流程实际执行
  `prepare-tmpinfo` 和 `make defconfig`。
- `python3 scripts/verify-fork-contract.py`、`python3 scripts/verify-fork-contract.py
  --mode build --config .config` 与 `python3 scripts/check-build-inputs.py --goal build
  --config .config` 均通过。
- `make -j12 download` 成功；完整 `make -j12` 成功。加入 Docker fw4 修复后再次
  运行 `make -j12`，固件也成功重新生成。
- `python3 scripts/check-build-artifacts.py --root bin` 通过：1 个 x86 固件 manifest、
  479 个 IPK；Passwall 与所需共享后端齐全，未发现 SSR Plus+ 应用或其语言包。
- 最终配置为 x86_64 generic、Linux 6.18.62、ext4 根分区 4096 MiB、SquashFS
  关闭。固件为
  `bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`。
- 用 QEMU/KVM 和 UEFI 启动该 x86 镜像。系统以 Linux 6.18.62 启动，根文件系统
  为可写 ext4；LAN 为 `192.168.5.1`。通过隔离的虚拟 LAN 客户端向 dnsmasq 请求
  DHCP，租约由路由器发放，地址 `192.168.5.173`；配置池为 start/limit `110/145`。
  `dockerd` 运行，Docker bridge 地址为 `172.17.0.1`，容器使用默认 DNS 解析并通过
  HTTP 访问外网成功。该运行检查覆盖 x86 QEMU 网络，不代表真实网卡或长期稳定性。
- Passwall 应用、中文包和 init 脚本均在镜像中；默认 `enabled=0`，没有代理节点，
  因此没有验证代理转发。Docker 仍报告 CPU、swap 与 I/O cgroup 限制支持不完整。
  没有刷写真实设备，也没有运行 Airoha、Qualcomm、Rockchip 或 SR1010 的启动/升级
  验证。

上游新增或更新的 patch 文件的 `git diff --check` 会报告 patch 内容中的尾随空格及
缩进空格；未改写这些上游 patch，避免改变补丁内容。完整 x86 编译、产物检查和
QEMU 启动均通过。

## 2026-11-03 本机同步与验证记录

本次在独立 worktree 中执行，未调用 GitHub Actions、推送分支、创建 PR
或修改远端规则。源码合并已快进合入本地 `master`。

- 同步前 fork：`658fd2fe481f13dc06444985a8f2e5def36a2071`。
- 上游：`95e79ab15f865aad738dbea23bc2e06bd7cf3df8`。
- 合并提交：`d8f2c3bca4a056db5de10833e84b168f54d3e3d4`。
- 逐项解决 Airoha AN7581 的 LED、网络、风扇、升级、Nokia MD DTS 与镜像规则
  冲突；保留上游新增设备及 PON/UBI 支持，同时保留 W1700K 和 Nokia MD
  原有设备功能与 U-Boot 产物。
- 使用 `scripts/sync-feeds.sh` 全量刷新全部 7 个启用 feeds，并处理官方 Perl
  覆盖、dockerd 补丁和 Go 版本要求。全量更新包定义，实际构建包由 profile 决定。
- 使用 `scripts/apply-profile.sh x86_64-passwall-docker --defconfig-only`
  展开 profile，再执行 `make -j"$(nproc)" download` 和 `make -j"$(nproc)"`；
  使用全部可用逻辑核心，完整构建成功。
- 回归测试运行 82 项，跳过 2 项，其余通过；构建前后 feed lock、fork contract、
  firmware manifest/IPK 包检查及产物 SHA-256 校验均通过。4 个相关 Airoha DTS
  完成预处理及 dtc 编译检查，尚未进行这些设备的完整构建或实机验证。
- x86 固件输出为 `bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz`，
  SHA-256 为 `bc006f259451f1b613e8f56a3b4d86f53021218c52f26741e9facce4485c9328`。
  gzip 数据流完整；末尾附带预期的 OpenWrt 签名元数据。

构建使用的 feeds revision：

| Feed | Revision |
| --- | --- |
| passwall_packages | `da712cf06cf4e6fd39e147fb36e6ec936003fcc9` |
| passwall_luci | `cde9833e1e4361953e6b48ce3f9ae158d37cf268` |
| packages | `2c49f07441cd0f42e9bd9dd3d2598e5050b56274` |
| luci | `f4c14a85d6daba73e158482167df26b85c26261a` |
| routing | `2d0f967bd6bd95d4c0d3c330e4713e79d75b4c54` |
| telephony | `d3bcb153813b1ff34b3dd0f1bf0dc913984f2921` |
| helloworld | `04fe559424048d44aaf7c53f3b3c9a775c513a3b` |

本次构建 lock、最终配置和日志保存在构建 worktree 的 `.cache/local-build/`。
按维护要求从 `master` 移除后续提交 `068bccb2a`，同时撤销其 feed lock/state
更新和新增的独立本机构建文档；因此 `master` 中的 lock/state 保持合并前记录，
不能据此复现本次全量更新后的包版本，应使用上述实际构建 lock。

用户升级后通过 SSH 进行了短时检查：Linux 6.18.60、ext4 根文件系统、
IPv4 LAN/WAN、DNS、Passwall 规则及公网 HTTPS 访问正常；已有 Docker 容器
全部运行，无重启或 OOM，有健康检查的容器均 healthy。发现 Docker CPU/I/O/swap
资源限制支持不完整、启动盘备用 GPT 位置警告、`/boot` 重复挂载、WAN6 未取得
有效地址及 Docker 数据盘使用率较高，均未在检查中修改。LuCI 返回登录页面，
尚未验证登录后的操作；上述结果不代表长期稳定性验证。

## 历史基线核对（2026-10-14）

设计基线为 `8ea4ab1af9c40e5e68bfab5bc89f4c7cf71feb1e`。2026-10-14 对远端
只读复核得到下表；这些 SHA 是本次经验证的初始化状态，不是以后运行时写死的
同步目标。每次运行都重新读取 fork 和 upstream 的当前默认分支，再固定完整
提交 SHA。

| 项目 | 本轮复核值 |
| --- | --- |
| fork 默认分支 | `master`，`2abb33d9b48e615081b64b35ef2b4f78b68bd6f2` |
| upstream | `coolsnowwolf/lede:master`，`dcafc376a688efb0887b661b3a98a4c41a725984` |
| 唯一 merge-base | `241650a12c1121c76ba6e82567f3cbd81e368d3d` |
| `B...U` 提交数 | fork 侧 67，上游侧 42；fork 侧包含历史导入，不等于独立定制补丁数 |
| 有效树差异 `M→B` | 126 个文件；包含 package、target、脚本和构建配置 |
| 冲突 | `target/linux/qualcommax/image/ipq60xx.mk` 中 `Device/EmmcImage` |
| 远端规则 | 默认分支 `master`；当时没有 classic protection，rulesets 列表为空 |
| 合并方式 | merge、squash、rebase 当时都允许；部署前仍需设置为只允许 merge |
| Actions 设置 | 仓库默认 token 权限为 write；工作流已逐 job 限权 |

`.github/upstream-state.json` 初始化记录已确认的共同历史点 `M` 和已复核的
fork 基线 `B`。后续候选合入后，state 随候选配置提交更新；同步程序仍会检查
旧 upstream SHA 和旧 fork base 都是新历史的祖先，并要求恰好一个 merge-base。
遇到重写、倒退或多 merge-base 会停止并生成 `history_review_required` 报告。

2026-10-14 的 EmmcImage 冲突报告包含 merge-base、fork base 和 upstream 三侧 blob ID。
fork 当前模板只声明 `factory.bin`、padding 为 6144k，并保留 sysupgrade 规则；
upstream 在迁移 Qualcomm DTS 时新增 `recovery.bin` 声明。冲突解决必须保留上游
DTS 迁移和其他设备变更，再按设备实际镜像路径逐项审查模板。禁止整文件采用
ours/theirs。相关设备包括 AnySafe E1、ZN M2、JDCloud RE-CS-02/07、RE-SS-01、
Link NN6000 v1/v2、Philips LY1800、Redmi AX5 JDCloud。

## 已实现的行为

### 状态、候选和历史

- `scripts/upstream-sync.py` 每次固定 `B`、`U`、`W`，验证上游仓库/分支、历史
  单调性和唯一 merge-base。报告包含 `M→B`、`M→U`、`B→C`、`U→C` 文件数、
  加删行数和路径；冲突报告包含三侧 blob ID 与复现命令。
- 若 `U` 已是 `B` 的祖先，结果是 `no_updates`，不推分支、不建 PR、不启动构建。
- 无冲突时生成两提交候选：先是父链为 `B`,`U` 的 merge commit，再提交 state、
  feeds lock 和候选 manifest。人工冲突解决通过 `register` 验证相同父链后登记。
- 分支和 `sync_id` 使用 `B12-U12-W12`：
  `sync/upstream-<B12>-<U12>-w<W12>`。manifest 仍保存完整 SHA；缩写碰撞或
  旧候选身份不匹配时会停止，保留旧分支，不覆盖或强推。
- controller 先查找唯一开放的 `sync/upstream-*` PR，再读取 manifest 中固定的
  `B/U/W`。没有候选时，`candidate_branch` 只表示计划分支；只有 `ls-remote`
  确认且 fetch 成功后才输出非空 `candidate_ref` 并传给 prepare helper。`register`
  同样要求这个已 fetch 的候选引用。即使上游 `U` 已前进，仍可按旧候选身份报告、
  验证和重试，不会因为上游每次前进就另建候选 PR。若默认分支 `B` 前进，旧候选报告为
  `candidate_expired`；仅非 report、非 dry-run 的 prepare/register 才将旧 `C` 的
  `upstream/ready` 置为 failure。report 与 dry-run 只生成本地报告和 Actions artifact，
  不写 status、分支、tag、PR、workflow dispatch 或 release。过期候选的构建与人工
  证据失效。维护者关闭过期 PR 后，须再次显式运行 `prepare` 才会准备替代候选。
- `report` 不刷新 lock；`prepare` 对已有候选复用原 lock。新候选只在首次准备
  时生成 lock，人工 `register` 也只在首次登记时生成。重试不会追随 feed tip。
- 候选修改后会以新的实际 HEAD 重新验证。`B` 前进后旧候选身份不匹配，需要
  新候选；不能沿用旧状态。重复触发会复用同身份的活动 build，已有成功状态且
  artifact 未过期时也复用；已完成但无可复用结果时要求显式 `retry_build`。
  真正创建新 dispatch 前，controller 先把候选 `upstream/ready` 设为 pending，
  防止旧成功状态在重试或 artifact 过期期间继续放行。
- 目前没有 schedule，因此 controller 只会在非 dry-run 的人工
  `workflow_dispatch` 下推候选分支、建 draft PR 和 dispatch build；从不写
  `master` 或强推候选。

下面的隔离目录流程只用于自动化候选流程中的人工 `register` 冲突解决。它不适用
于本次无文本冲突的本地 `master` 合并；本次没有推送候选分支。

手动冲突解决先在隔离目录固定 `B/U`，以 `B` 为第一父提交创建 merge，再逐个
审查冲突 hunk：

```sh
B=YOUR_FULL_BASE_SHA
U=YOUR_FULL_UPSTREAM_SHA
W=YOUR_FULL_WORKFLOW_SHA
CANDIDATE_BRANCH="sync/upstream-${B:0:12}-${U:0:12}-w${W:0:12}"
git checkout --detach "$B"
git merge --no-commit --no-ff "$U"
# 手工审查并编辑冲突；不要整文件采用 ours/theirs
git add path/to/reviewed-file
git commit -m "Merge upstream candidate"
git push origin "HEAD:refs/heads/$CANDIDATE_BRANCH"
```

随后从默认分支人工启动 `Sync-Upstream`，选择 `register` 并传入该候选分支。
程序验证 merge 父链和文件状态，生成 lock/state/manifest 的登记提交；候选 PR
和构建仍由 controller 完成。

### fork contract 与功能边界

`.github/fork-contract.yml` 和 `scripts/verify-fork-contract.py` 检查：

- Passwall feed 顺序、LuCI 分支，以及安装后的 provider symlink；
- x86 profile 中每个 diffconfig 值是否在实际 `.config` 中保留；失去 target
  选择或把禁止的 `trojan-plus`、`luci-app-ssr-plus`、
  `luci-i18n-ssr-plus-zh-cn` 设为 y/m 都会失败。Kconfig 因依赖关闭而省略
  明确设为 n 的符号时按关闭处理；Passwall、Docker 和共享后端的正向选择仍必须存在；
- contract 自身固定必需的 target、Passwall/transproxy、Docker、firewall、代理和
  存储选择；候选 profile 与生成 `.config` 分别对照可信 contract，二者同时删掉
  选择也会失败。配置迁移须先审查并显式更新 contract；
- LAN 默认值 `192.168.5.1`、DHCP start/limit `110/145`；
- 官方 Perl overlay 和 dockerd patch 的锁定摘要；
- Airoha、Qualcomm、Rockchip 设备路径/关键字段、AN7583 `CONFIG_CRYPTO_HW`，
  以及 Qualcomm EmmcImage 与设备清单。
- 候选中的 workflow 仍保留 read-only/artifact-only build、显式 source check 和
  独立 default-branch publisher；controller 的 push 只能指向候选分支。候选若
  改动发布权限边界或 master 写入路径会失败。

contract 提供可自动核对的保护项，不替代对全部 126 个有效树差异的人工语义
审查。保留历史导入设备功能；上游已有缺陷继续按本仓库既定边界跟踪，不借
同步增加 driver workaround 或升级 kernel/backport patch。x86 CI 不能证明设备
镜像、升级、校准或实机网络行为正确。

### feeds lock 与构建输入

`.github/feed-lock.json` 记录所有启用 feed 的 URL、配置分支、顺序和完整 SHA，
并固定官方 Perl 的完整 revision、目录 tree 和内容摘要，以及 dockerd patch 的
SHA-256。候选的 manifest 保存 lock 摘要。`scripts/feed-lock.py` 可创建、物化、
校验和计算 lock 摘要。

`scripts/sync-feeds.sh` 先解析所有启用 feed 的完整 SHA，在隔离的临时源码目录
完成安装、Perl/Docker 覆盖、索引生成和 Xray/Sing-Box Go 版本要求检查。源代码
压缩包必须通过 feed 中的 `PKG_HASH`；全量同步将源码和 `go.mod` 摘要及最低 Go
版本写入锁的 `go_packages`。全部成功后才替换 feeds、包链接和锁，替换失败会
回滚。旧 feeds、包链接和锁保留在 `.cache/feed-sync/backups/`。

`scripts/sync-feeds.sh --locked` 使用同一隔离流程，但仅消费既有锁，不刷新远端
分支或修改锁。两个模式均拒绝已有 `feeds.conf`，拒绝用户的本地提交、staged、
unstaged、untracked 改动；仅允许匹配已知摘要的 Perl/Docker 自动覆盖。旧版
Perl 覆盖可通过官方缓存提交树摘要识别。所有 feed 工作树均进行核对。
`apply-profile.sh --locked-feeds` 安装锁定输入后再展开 profile。

`apply-profile.sh` 不带参数时会全量更新 feeds 并刷新 lock，这属于主动选择新版本
的操作。使用已提交 lock 构建时，明确运行
`scripts/apply-profile.sh x86_64-passwall-docker --locked-feeds`；不要为了绕过构建
问题而更新全部 feed。全量同步只用于审查并选择 feed 更新。同步失败或选择性维护会
阻断后续构建，需成功完成全量同步或锁定安装后恢复。构建前检查源代码 Go 要求以及
已有 OpenWrt Go 编译器是否与 feed 版本一致；重建 golang/host 的 clean/compile
路径仍可使用。`make` 重试使用已安装的同一输入，不刷新 feed 或 lock。

构建在开始和结束时核对 lock 与 fork contract。artifact 保存 lock、实际 feed
revision、`.config`、diffconfig、package manifest、buildinfo、checksums、contract
结果和 `sync-validation.json`。另外单独上传仅含 validation JSON 与 lock 的小型
artifact，供状态汇总读取；汇总器不下载/解压固件大包。这样锁定源码输入，不承诺
工具链环境或全部下载源字节级可复现。汇总需要大构建 artifact 与小验证 artifact
都仍有效；任一过期都会阻止 ready。

#### Passwall profile 的 SSR Plus+ 排除

上游提交 `58dd9b9cb`（2026-08-31）启用了 `helloworld` feed；fork 提交
`f7b903cf4`（2026-09-10）合入该变化。`include/target.mk` 一直把
`luci-app-ssr-plus` 放在默认 LuCI 包列表中，而 x86 Passwall profile 原先没有显式
关闭它，因此 `make defconfig` 会同时选中该应用和可用的中文包。

profile 现在明确关闭 `luci-app-ssr-plus` 与 `luci-i18n-ssr-plus-zh-cn`。
`helloworld` feed 保持启用，因为 profile 仍从中使用共享软件包；带有 `ssr` 名称的
`shadowsocksr-libev-ssr-local` 和 `shadowsocksr-libev-ssr-redir` 也是 Passwall 所需
后端，不能按名称删除。fork contract 在 profile 和生成配置上禁止 SSR Plus+ 应用，
并允许 Kconfig 因依赖关闭而不输出语言包符号。

`scripts/check-build-artifacts.py` 在固件打包前检查每个 firmware manifest 和待上传
IPK 集合：拒绝 `luci-app-ssr-plus`、所有 `luci-i18n-ssr-plus-*`，并确认 Passwall、
中文包及 contract 列出的 Shadowsocks/SSR、Xray、Sing-box 等共享后端仍在 manifest
和 IPK 集合中。CI 在打包前扫描 `bin/`，发布前再扫描待发布的 manifest 汇总和软件包
压缩包；本地可运行：

```sh
python3 scripts/check-build-artifacts.py --root bin
python3 scripts/check-build-artifacts.py --release-assets release-assets
```

### Actions 版本和异步结果

`Sync-Upstream` 只允许 `workflow_dispatch`。它将当前可信 controller SHA `W`
写入 `ci/sync-control-<W12>` 固定 tag，并显式 dispatch `openwrt-ci.yml`，
传递候选 `C`、`B/U/M`、lock 摘要和 `sync_id`。代码固定 REST API 版本
`2026-03-10`，要求 dispatch 响应包含 `workflow_run_id`，随后核对 workflow ID、
event、tag ref、head SHA、run title、source SHA 和 attempt。没有 ID、身份不符、
错误 attempt 或重复活动 run 不会退化为寻找“最近一次运行”。

候选 `pull_request` 预览构建被跳过，不会写 `upstream/ready`。普通 PR 也不直接由
PR 自带的 workflow 构建：`pr-build-dispatch.yml` 在 `pull_request_target` 的可信
base 版本中运行，只读取 PR 的精确 head/base/merge SHA，不 checkout 或执行 PR
代码；它校验当前 PR 和默认分支后，将只读构建 dispatch 到固定的
`ci/sync-control-<W12>` tag。构建使用 PR merge SHA，GITHUB_TOKEN 只有 contents
read。PR 即使修改或删除编译 workflow 中的步骤，也不能改动这次已固定的控制版本。

PR 汇总器另外读取 GitHub API 中 base 与 merge commit 对应的
`.github/workflows/openwrt-ci.yml` blob，要求完全相同；并要求 PR merge commit 的
父提交顺序严格为 `[base, head]`。artifact metadata 的 workflow SHA 必须等于 PR
base SHA，dispatch run 的 ref/head SHA 必须对应同一个 `W`，metadata 中的 PR
number/head/base/merge SHA 还须与当前 GitHub PR 完全一致。仅有 workflow ID、job
名称、artifact 自报值或 PR 的 `github.workflow_sha` 都不能建立信任。候选 PR 也
只接受显式 dispatch 的固定控制版本；候选的 `upstream/ready` 写在实际候选 HEAD。

`sync-result.yml` 在 `workflow_run: completed` 和 PR 评论变更后从默认分支运行可信
汇总程序，读取精确 run/attempt 的 jobs 和 artifact，核对候选当前 HEAD、PR
head/base/merge SHA、当前默认分支、候选 manifest、feed lock 和实际 feed revisions。
`validate_source`、`build_openwrt` 必须都为 success；skipped、失败、run/attempt
不匹配、artifact 缺失/过期、候选被改或默认分支前进都不能通过。汇总器只在当前
默认分支 workflow 中运行，写 status 的 token 不用于执行 PR 代码。

实际差异按固定 `B/U/C`（普通 PR 使用精确 base/merge）送入
`scripts/platform_impact.py`，生成平台必需检查计划。当前映射为：Qualcomm IPQ60xx
要求 `image_build`、`dts_review`、`upgrade_review`；Airoha AN758x 要求
`image_build`、`upgrade_review`、`device_review`；Rockchip RK3568 要求
`target_build`、`sgmii_qsgmii_review`。通用 kernel/target/toolchain 路径按全部平台
处理。`validate_source` 和 x86 构建成功不替代这些验证。每项证据都须通过 PR
评论中的 `upstream-sync-evidence` JSON marker 绑定到当前候选 SHA，并由非 PR
作者、针对当前 head SHA 的最新 APPROVED review 提交；证据包含结果、HTTPS URL
和 SHA-256。缺少证据保持 pending，失败证据使状态失败；候选 SHA 或 PR head 改变
后旧证据不能复用。评论被编辑或删除时会重新聚合。汇总器检查 URL 与摘要格式，
不下载证据文件；证据内容仍由 reviewer 审核。先对当前 HEAD 提交 APPROVED review，
再发布或编辑证据评论，以触发可信汇总器重新计算。每次评论重算会先把当前目标
status 设为 pending，因此 API/证据读取失败也不会留下旧 success。例如：

```text
<!-- upstream-sync-evidence:{"candidate_sha":"<full SHA>","platform":"qualcomm_ipq60xx","check":"image_build","result":"pass","evidence_url":"https://example.invalid/evidence","sha256":"<64 hex SHA-256>"} -->
```

候选 PR 查询使用 REST `GET /repos/{owner}/{repo}/pulls` 的 `head=owner:branch`
过滤器（不是 `owner/repo:branch`），并进行 URL 编码。汇总器要求唯一结果的
`head.ref` 等于完整 `sync/<sync_id>`、`head.repo.full_name` 等于当前仓库、`head.sha`
是完整 40 位 SHA 且等于 controller run-name 中的 source SHA；随后校验 PR base 与
manifest 固定的 `B`、manifest 中完整的 `B/U/W` 和精确 run-name。fork PR、错误或缩短
SHA、重复 PR、模糊标题都不能被当成候选。评论触发聚合使用同一 branch、repo、SHA、
manifest 和 run-name 规则；缺少平台证据时保持 pending。

成功/失败/pending 写在实际候选 commit 或普通 PR merge commit 的
`upstream/ready` status context。普通 PR 不要求修改 upstream state。
同一 run 的 attempt 汇总串行处理；若旧 attempt 的 webhook 晚于新 attempt 到达，
旧结果以 neutral 忽略，不写 status。若同一候选有更新的独立 run，或同一 PR 有
更新的构建 run，旧 run 也以 neutral 忽略，避免较晚到达的旧 webhook 覆盖新结果。

workflow dispatch REST API 在本轮采用的官方版本 `2026-03-10` 返回
`workflow_run_id`（HTTP 200 JSON）；代码不再实现旧版空 204 响应的“找最新 run”
兜底。这是根据 REST 文档确认的版本契约，不是未验证的行为假设。

### 构建和发布隔离

`.github/workflows/openwrt-ci.yml` 的 `validate_source` 与 `build_openwrt` 权限
为只读；checkout 关闭持久凭据，构建只上传 14 天 artifact。候选 artifact 永不
进入 publisher。

独立 `publish_release` 仅能从默认分支 `workflow_dispatch` 且没有 `sync_id` 时
运行。它下载本次 run 的 artifact，核对源码 SHA 等于 dispatch SHA 和发布前重新
读取的当前默认分支 HEAD，检查 workflow/source/run/attempt/profile/lock metadata
与 checksums 后才写 history/latest release。默认分支构建 SHA 前进后会拒绝发布。

## 本地验证

本地回归测试以临时 Git 仓库和模拟 GitHub CLI/API 覆盖无更新、正常
merge、EmmcImage 三侧冲突、上游历史改写、多 merge-base、候选修改、base 前进、
手工冲突登记与重复复用、feeds/overlay staged/unstaged/untracked 漂移、profile 与
生成配置同时丢失必需选择、PR workflow blob 被替换或删除、任意 W/伪造 metadata、
受影响平台证据缺失与候选 SHA 变化、错误 run/attempt、skipped job、artifact
过期、release notes 中的反引号/美元符号/换行，以及发布写权限隔离。SSR Plus+
回归还覆盖 profile/`.config` 的 y/m 反选、依赖关闭后缺失的语言包符号、Passwall
或共享后端缺失，以及 manifest/IPK 清单中的禁用包。实际 Kconfig 展开由
`scripts/apply-profile.sh x86_64-passwall-docker --defconfig-only` 执行；展开后应看到
SSR Plus+ 未选择而 `CONFIG_DEFAULT_luci-app-ssr-plus=y` 仍保留。

执行：

```sh
python3 -B -m unittest discover -s scripts/tests -v
```

测试不访问 GitHub、不推送、不运行固件构建，也不安装真实 feeds。上线前仍需手动
验证 GitHub 的 `pull_request_target`、`workflow_dispatch`、`workflow_run` 与
`issue_comment` payload、status 在 PR 页面显示方式、PR 审批策略和真实 artifact
下载/API 权限。

## 部署步骤

### 1. 部署实现并设置仓库权限

本步骤是首次将自动化工作流部署到 GitHub 默认分支时的权限检查。工作流和 helpers
已经在本地 `master`；2026-11-12 的上游合并按授权直接在本地 `master` 完成，没有
推送。GitHub Actions 的实际触发、权限和远端发布流程仍需单独验证。

在 Settings → Actions → General：

1. 将全仓库 `GITHUB_TOKEN` 默认权限设为 **read repository contents**；工作流
   中明确需要写入的 job 会使用声明的最小权限。
2. 允许本方案实际使用的 actions：`actions/checkout@v7`、
   `actions/upload-artifact@v7`、`actions/download-artifact@v7`。不要为此开放
   workflow 创建新的 PAT 或长期凭据。
3. 确认维护者可运行 Actions。`Sync-Upstream` 需要写候选分支、创建/更新 draft
   PR、创建固定 `ci/sync-control-*` tag、调用 workflow dispatch 并写候选 pending
   status；`PR-Build-Dispatch` 需要读取 PR、创建固定 tag、dispatch 和写 PR pending
   status；`Sync-Result` 需要读取 actions/artifacts、PR/reviews/comments 并写
   commit status。`OpenWrt-CI` 的 build job 只需要 contents read；只有独立
   publisher 有 release/write 权限。不要让 PR 构建使用有写权限的 token。
4. 为 `ci/sync-control-*` 配置 tag ruleset，禁止更新和删除，允许 controller
   创建新 tag；限制管理员绕过。程序会拒绝复用指向别的 `W` 的现有 tag，
   ruleset 则防止 tag 创建后被重指向。

### 2. 手动 report 与候选试运行

1. 从 `master` 手动运行 `Sync-Upstream` 的 `report`，同时勾选 `dry_run`。
   检查报告中的当前 `B/U/M`、唯一 merge-base、四组有效差异、候选分支身份和
   冲突 blob ID。
2. 运行 `prepare` 并勾选 `dry_run`，检查候选树、fork contract 和新 lock。
   这会在 runner 本地生成对象与报告，不推分支、不建 PR、不 dispatch。
3. 本轮已知 EmmcImage 文本冲突，人工完成上一节的固定 `B/U` merge 和专项
   review 后，运行 `register`。检查登记报告和 draft PR 的 `B/U/C/W/L`。
4. 确认候选 PR HEAD 等于报告 `C`，workflow run 使用固定 `W` 的控制 tag，且
   metadata 的 run ID/attempt、source SHA、lock digest 与候选一致。候选直接
   `pull_request` 预览不会计入 ready；等待固定控制版本的显式 dispatch build。
   对平台计划中的每项检查，reviewer 先对当前 HEAD 提交 APPROVED review，再发布
   绑定 `C` 的证据评论，然后确认 `upstream/ready` 离开 pending。
5. 如果构建失败或 artifact 已过期，审查原因后重新运行 controller，并勾选
   `retry_build`。同一成功且 artifact 未过期的 build 会幂等复用。

### 3. 验证受影响平台并配置 master 规则

自动化候选的首次远端构建和平台证据流程仍未验证。2026-11-12 的本地完整 x86 构建
与 QEMU 运行记录见本页顶部；它不替代 GitHub Actions 流程和以下设备专项检查：

- Qualcomm IPQ60xx：上述九类设备的 factory/sysupgrade 产物、DTS、caldata 和
  upgrade 路径；逐设备核验 EmmcImage 的 6144k padding 与镜像声明。具备设备时
  实测 recovery/刷写和 sysupgrade 路径。
- Airoha AN7581 Gemtek W1700K 与 Nokia XG-040G-MD：UBI image、bootloader、fan
  服务和 upgrade；AN7583 确认 `CONFIG_CRYPTO_HW=y`。需要设备时实测启动与升级。
- Rockchip RK3568 ROCK 3B：6.18 SGMII/QSGMII patch 应用和相关 target 编译；有
  设备时实测网口与启动。

完成普通 PR 的可信 dispatch、`upstream/ready` 页面与平台证据验证，以及候选 PR
的显式 dispatch 验证后，再
为 `master` 配置规则：必须经 PR、required status `upstream/ready`、要求分支
更新到最新 base、禁止直接 push 和 force push、限制管理员绕过。同步候选须有
人工 review，并在 HEAD 改动后重新审查。仓库只允许 merge commit；关闭 squash
和 rebase，以保留 upstream merge 父链。若维护者人数不足以满足 GitHub 的
review 数量规则，应先指定另一名 reviewer 或书面确定规则例外，再开放候选合入。

### 4. 合入与正式发布

候选的 `upstream/ready` 和平台审查都通过后，确认 PR base 仍是报告中的 `B`、
HEAD 仍是已验证 `C`，使用 **Create a merge commit** 合入。禁止 squash/rebase。
合入后核对 upstream `U` 仍为 `master` 祖先，并记录实际默认分支合入 SHA `R`。

从 `master` 手动运行正式 `OpenWrt-CI`，source SHA 显式指定为 `R`，不传
`sync_id`：

```sh
R=YOUR_FULL_COMMIT_SHA
gh workflow run openwrt-ci.yml --ref master \
  -f source_sha="$R" \
  -f build_reason=upstream-sync-release
```

只有实际默认分支仍指向 `R` 的成功构建才能发布；若分支前进，保留 artifact，
对当前默认分支 SHA 重新构建。

### 5. 之后再开启 schedule

完成至少一次手动候选、候选构建、required status、人工 merge 和正式发布闭环，
再单独审查一个仅增加定时触发的提交。例如在
`.github/workflows/sync-upstream.yml` 保留 `workflow_dispatch` 并增加：

```yaml
  schedule:
    - cron: "17 3 * * *"
```

该 UTC 时间只作为维护者示例。schedule 仍运行相同的候选 prepare/controller，
不会直接更新 master；最多复用一个身份完全匹配的候选。发布 branch rule、权限、
artifact 保留期和通知责任都确认后，才合入这个 schedule 提交。保持
`retry_build` 默认关闭，失败/过期候选需人工判断后显式重试。

## 技术依据

- GitHub Actions context、`workflow_dispatch` 和 `workflow_run`：
  [Contexts](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts)、
  [Events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)。
- GitHub `pull_request_target` 安全说明（不得 checkout/执行不可信 PR 内容）：
  https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target
- Actions REST workflow runs API（精确 run ID/attempt）与 workflow dispatch：
  https://docs.github.com/en/rest/actions/workflow-runs
  https://docs.github.com/en/rest/actions/workflows
- GitHub CLI `gh pr list --json` field list（候选发现读取 `headRepository` 以排除 fork PR）：
  https://cli.github.com/manual/gh_pr_list
- GitHub REST pull request list 的 `head` 参数格式为 `owner:branch`，并返回 `head.ref`、
  `head.sha` 和 `head.repo`：
  https://docs.github.com/en/rest/pulls/pulls#list-pull-requests
- Workflow dispatch REST API：
  [Create a workflow dispatch event](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)。
  Context7 核对了 API 与 Actions 语义；Tavily 于 2026-10-14 复核官方 REST 文档，
  dispatch 响应版本 `2026-03-10` 含 `workflow_run_id`。
- REST API 变更说明：
  https://docs.github.com/en/rest/about-the-rest-api/breaking-changes
- GITHUB_TOKEN 事件触发限制：
  [Automatic token authentication](https://docs.github.com/en/actions/security-for-github-actions/security-guides/automatic-token-authentication)。
- Required status checks 和分支保护：
  [Protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)。
- Actions 版本：沿用本仓库现有 checkout v7 和 artifact v7，没有借本次同步升级 action。
