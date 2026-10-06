# 2026-10-04 五五双系统部署记录

## 2026-10-05 更新：Fastboot 菜单项真机结果（未通过）

- 本轮按用户授权固化 boot_a：镜像 `artifacts/op8-dualboot-lpi-cd3-persistent/boot_a.img`，
  sha256 `ca3f521f9d241898f502985b75a2302f6d83e1a21b5860584777c3072afa3dbb`，
  profile `configs/local-op8-dualboot-lpi-candidate.json`（五五开，`linux_root_configured:true`），
  只写 boot_a、未重启、未写 persist/recovery/userdata/vbmeta。
  记录 `artifacts/device-trial-20261004/boot-entry-190038/result.json`（`success:true`）。
- 该镜像倒计时为 3 秒（`src/xboot.env` 的 `xboot_menu_delay=3`），并含统一高度、X-BOOT
  品牌、第 7 项 Fastboot。菜单其余项的启动行为未在本轮重新验证。
- **用户报告：选择 Fastboot 菜单项后无法进入 fastboot mode（原厂 ABL 未进入 fastboot）。**
  即 `xboot fastboot` 的 PMIC PON reboot-mode 路径在本机未生效。无法从本次判断是 PON 寄存器
  写入未执行，还是原厂 ABL 不采用该编码；该项**当前不可用，标记为未解决**。没有发生分区写入。
- 回滚镜像保留：兄弟目录 `../AOSP-OP8/out/xeinos-stock-calibration-20261004/current-backup/boot_a.img`
  （sha256 `0375b50bf24d22701249267d2b4a7682995414569084983f02522e8ebf2e7e29`）。
- 现象：重启后又回到旧 X-Boot。**原因未完全确定。** 可能是本项目屏蔽
  `op8-mark-slot-successful` 导致 A/B 重试耗尽后切到另一槽（旧版留在 boot_b，仓库历次
  固化只写 boot_a、从未动 boot_b）；**也可能**是其它 agent 在此期间并发刷写了 `boot`
  镜像/槽，把当前镜像覆盖回旧版。两者当时无法区分，未做隔离验证。boot_b 备份 sha256
  `190b64cfd641e93d9c6402d5a2de58613a0b4f222656c8eef6384ed49f1d61d7`（96 MiB，`ANDROID!`）。
- 处理（用户授权）：把同一新版镜像写入 **boot_b 并重刷 boot_a**，再 `set_active a`。
  写入后 `current-slot=a`、两槽 `unbootable=no`、`retry-count=7`、`successful=no`。
  只写 boot_a/boot_b，未写 persist/recovery/userdata/vbmeta，未重启。
  记录 `artifacts/device-trial-20261004/boot-both-211803/`。此后无论 ABL 落哪个槽都是新菜单。
  注意：FIT 的 Android 负载按槽 a 构建，若 ABL 落在 b，Android 入口可能因槽不一致拒绝，
  Linux 不受影响；如需从 b 起 Android 需另做 b 槽负载。
- 追加：菜单新增 `Reboot`/`Shutdown`（`xboot reboot`、`xboot shutdown`），项数上限提到 10。
  重新打包并**再刷两槽**：source sha `07b64770…`、persistent `49395622…`，
  记录 `artifacts/device-trial-20261004/boot-both-rs-212933/`。只写 boot_a/boot_b，
  未写 persist/recovery/userdata/vbmeta，未重启。Reboot/Shutdown 未真机验证。
- 真机结果（rs3/rs4 之后）：**Reboot 可用、Shutdown 可用**（直写 `qcom,pshold`=0 掉电）；
  **Fastboot 项仍失败**——先写 `misc` 的 BCB `bootonce-bootloader`（原厂 `reboot bootloader`
  用同机制）再复位，仍未进原厂 fastboot；屏上未报 scsi/misc 错误，说明 UFS/SCSI BCB 写入
  在 X-Boot 侧未成功或 ABL 未采用。`xboot fastboot` 仍标记未解决。
- 另：手工 `fastboot flash misc`（置槽 a `successful=1`）后，`getvar slot-successful:a`
  仍为 `no`，说明该 ABL 的 A/B 元数据位置/格式与 AOSP `libboot_control`（`misc` 偏移
  `0x800`）不一致，或被重初始化；“防回退”硬保证未成立。
- rs4 镜像 `artifacts/op8-dualboot-lpi-rs4-persistent/boot_a.img`（sha `452effb5…`）已刷两槽，
  记录 `artifacts/device-trial-20261004/boot-both-rs4-003512/`。
- 进一步静态分析原厂 ABL（`device-work/20260930-<serial>/abl-decompressed-3078.bin`）：
  它用 **PMIC PON 重启原因**（`CheckPMICRebootReason`/`GetAllPonReasons`/`PmicPwrOnProtocol`）
  选择 fastboot/recovery，**没有** `bootonce-bootloader`/`boot-fastboot` 字符串（不读 misc BCB）。
  据此改为 PON + **QCOM 看门狗热复位**（`qcom_wdt` `wdt_reset` 写 `WDT_RST=1`，只复位 AP、PMIC 不掉电）。
  rs5 `artifacts/op8-dualboot-lpi-rs5-persistent/boot_a.img`（sha `d5cb2444…`）刷两槽，
  记录 `artifacts/device-trial-20261004/boot-both-rs5-004838/`。
- **结论：`xboot fastboot` 真机仍失败，标记未解决。** Reboot、Shutdown 可用。

## 当前实测状态（2026-10-04 16:38 更新）

- boot_a 当前是保留菜单、局部重绘、USB 控制台的原已验证 U-Boot，加上修复 LPI 音频时钟 deferred probe 的 Android 内核。96 MiB 镜像：`artifacts/op8-android-lpi-persistent/boot_a.img`，SHA256 `5ce60482cda981737ac56db49bca91c336498c04db9610c08450849c52c94664`；运行 GNU Build ID `9ab44be7bc8cd3dc2afad8ee6b9a1740a8126d84` 已从真机 notes 核对。
- 普通重启从固化入口完成 XeinOS 启动，`ro.boot.xboot=1`；内核启动至 `boot_completed` 16.233 秒，不包括 X-Boot 菜单倒计时。SoundTrigger 启动 7 ms，无 WMS BOOT TIMEOUT、Java fatal、native fatal 或 ANR。两次临时启动分别 16.152 / 15.598 秒。
- Android 强制静音已按用户新要求关闭；`audio.primary.kona.so` 与 `sound_trigger.primary.kona.so` 均真实加载，`kona-mtp-snd-card` 正常注册。无 LPI 缺时钟警告。诊断 HAL 文件仍保留但未被选用；Linux 负载仍保留原诊断配置，本轮未重测 Arch 音频。
- vendor_a 已部署 F74 喇叭最小修正：只改变 `/vendor/etc/audio_platform_info.xml` 的 31 个既有输出接口映射，XML SHA256 `b81c4c90ec5d93f93a6cb325a44e0eeecbacbbaa344312382022e39f50af2352`。整分区 SHA256 `614566a694120f5be6b4c6b00fbf49f53322b8af934ad6a6ac19552e8ca337a7`，2207 项路径、标签、权限、硬链接均保持；AVB 原盐、FEC2 和容量保持。两项已从运行设备重新计算核对。试听音质尚未验收。
- ThemeInitializationObserver 的缓存回放与 phase600 修复已部署到 system_a；services.jar SHA256 `9bf7121f40270cbd1fdc85778b4087ff35e4164ab149ee90a2573e53201ee071`，本轮未重新写 system_a。音频和显示等待为两个独立问题。
- 本轮仅写 boot_a、vendor_a；userdata、metadata、persist、recovery、vbmeta、Linux 根分区未写入。原启动、vendor 回退镜像和全部配置哈希保留。
- Arch 保留原五五分区与可工作负载；此前临时菜单入口到 Plasma、触摸自动加载及 BPF/BTF 修复已实测。本轮没有验证固化入口的 Arch、断电冷启动或 Linux 重启延迟；重复 SLPI handover 仍为未解决项。
- 音量键切换已获用户确认。此前显示闪烁的局部重绘版本保持，新图标外观仍待用户确认。

证据：`artifacts/device-trial-20261004/android-lpi-baseline-163025/result.json`、
`android-lpi-candidate-complete-163254/result.json`、`android-lpi-candidate-second-163424/result.json`、
`android-speaker-persistent-163720/result.json`、`android-speaker-persistent-verification/result.json`。
官包相机提取已完成，实际整合边界见 `artifacts/f74-camera-audit-20261004/README.md`；未替换当前工作相机。

以下为按阶段保留的历史记录，旧阶段的“尚未完成”不代表以上最新状态。

## 已确认

- 旧阶段 X-Boot → XeinOS 直接交接成功：`sys.boot_completed=1`、
  `ro.boot.xboot=1`、诊断音频 `default`。不是崩溃后回退原 boot。
- 用户在明确说明重新分区及数据清除的问题下回复“对半55开”。
  Android userdata 调整为 118,003,957,760 字节，新增独立 `linux_root`
  为 118,004,645,888 字节，各约 109.90 GiB。
- `scripts/install_half_gpt.py --apply` 在 root recovery、整块 LUN 无挂载、
  userdata/metadata 无 device-mapper holders 时执行。先写备份 GPT，后写
  主 GPT，逐份回读和 CRC/一致性验证通过；其余 22 个分区条目逐字节保持。
  记录 `artifacts/device-trial-20261004/half-gpt-034903/result.json`。
- 重启 recovery 后，内核已识别 `/dev/block/sda24` 为 `linux_root`。
  标准 recovery `--wipe_data --show_text` 按新 userdata 容量重建数据；
  日志确认 `size 118003957760` 和 `Data wipe complete.`。
  记录 `artifacts/dualboot-half/recovery-wipe.log`。
- USB 试验镜像已临时启动，手机枚举为 `0525:a4a7`、
  `X-Boot USB command console`，控制接口 CDC 2/2/1、数据接口 0a/0/0。
  这是机端枚举验证，尚不能代表串口命令收发成功。

## 主机产物

- `artifacts/op8-dualboot/xboot-op8-experimental.img`：美化菜单、USB 控制台、
  15 秒默认 Android、专用 Linux PARTUUID、两系统静音的实验镜像。
  目前该美化版本尚未临时启动或固化到手机。
- `artifacts/menu-preview.png`、`menu-transition.png`：同一 C 绘制代码的
  1080×2400 预览，红橙黑、平面标志与 Noto Sans 抗锯齿字体。
- `artifacts/arch-dualboot/archlinux-xboot-root.sparse.img`：独立复制的完整
  Arch Linux ARM / Plasma 根系统，源镜像不变；标签、机型 marker、
  精确分区扩容保护、静音、USB 调试衔接已准备。离线 e2fsck 和 sparse
  回读通过。详细身份见同目录 `manifest.json`。
- `artifacts/qemu-linux-root/results.json`：同一真实 Linux 7.2.5 内核运行
  实际 X-Boot PID 1，合成 ARM64 ext4 根通过 switch_root；错误标签和
  缺失机型 marker 均拒绝。这不是手机或完整 Arch 桌面启动验证。

## 当前阻塞与继续步骤

2026-10-04 11:02 主机匹配的 CDC-ACM 模块已由用户加载。
实际 `/dev/ttyACM0` 命令收发通过：`xboot list` 校验 Linux/Android
负载成功，`button list` 和 `dm tree` 可读。当前按键注册重复的
Volume Down，GPIO Volume Up/Down 在未操作时均报告 on，尚未修复。

旧 USB 临时镜像（SHA-256 `800e2c2898cd005cd8c809c226ef1668b85f19870ec05440993610c3e182394d`）
执行 `xboot boot android` 后进入 `05c6:900e` CrashDump，不能认定交接成功。
已通过 Sahara MemoryDebug 保存区域表与小型诊断区域至
`artifacts/dualboot-half/crashdump-usb/`，没有写存储或发送重启命令。
其中 KMSG 和 device_info 包含此前 9 月 5 日运行系统的记录，不能把它们
视为当前交接的内核日志。具体停在 USB teardown 还是 kernel early boot
仍需新增屏幕阶段诊断判断。

用户已被请用按键进入 bootloader。后续：

1. 安装独立 Arch 根系统：`scripts/install_arch_root.py --apply`，只写
   `linux_root`，不重复清数据，不写 persist。
2. 修复并定位 USB 到内核的交接，临时启动美化镜像，分别核对 Linux
   实际根 PARTUUID、容量、图形会话、静音和 USB；Android 核对
   `ro.boot.xboot=1` 和 `sys.boot_completed=1`。
3. 两套系统真机验证后固化启动入口，保留现有 recovery 和 boot 备份。

五五 GPT 与 Android 数据重建已完成；Arch 根系统尚未写入，
美化菜单尚未真机显示，完整双系统仍待验证。

## 可复现入口

```sh
python3 scripts/build.py op8 --jobs 32
python3 scripts/build.py qemu --jobs 32
make test check
python3 scripts/qemu_smoke.py
python3 scripts/linux_root_smoke.py
python3 scripts/package.py --profile configs/local-op8-dualboot.json --output artifacts/op8-dualboot
python3 scripts/verify.py --output artifacts/op8-dualboot
```

GPT 和刷写工具默认只显示计划；`--apply` 仅针对本次已授权、固定身份的
当前主板使用。它们不是任意 OnePlus 8 的通用安装器。

## 11:19 后续实机结果

`linux_root` 完整 sparse 刷入成功（190.504 s），记录：
`artifacts/device-trial-20261004/arch-root-install-111600/`。
此次未写 userdata、persist 或 boot 分区，未自动重启。

临时启动带阶段诊断的美化镜像后，USB 再次命令收发成功。
`xboot usb-stop; xboot usb-resume; xboot usb-state` 独立停止测试
也进入 CrashDump；该轮完全未执行 `booti`，故至少当前失败发生在
USB 停止路径而非 Android 内核。发现上游 ACM 接收完成回调
未检查请求 status，在 endpoint shutdown giveback 时会重新排队；
正在修复并增加真实回调模拟检查，尚未确认修复后的实机结果。

Arch 根已写入，但 Linux 实机 switch_root 和桌面尚未验证；
美化版已临时执行，屏幕实际显示仍待用户确认。

USB shutdown 修复版已准备：
`artifacts/op8-usb-fixed/xboot-op8-experimental.img`，SHA-256
`e4a232d5fdce64d576ed1820303bc1b6c5d57e5b4925901f4811ad443b002129`。
38 项 host checks 和独立 AOSP 打包验证通过；真实 RX/TX callback
经 ASAN/UBSAN 检验 shutdown 不重复排队。待从 CrashDump 返回
bootloader 后临时测试，不因 host checks 就宣称实机已修复。

## 用户报告：Linux 重启时持续等待

用户在完整匹配模块二次启动后报告：重启日志一直等待某对象。
本轮由 `systemctl reboot --reboot-argument=bootloader` 发起，USB getty
已退出，但 Arch USB gadget 仍枚举，尚未返回 fastboot。具体等待的服务/
设备名尚未确认，已请求用户提供屏幕文字；不能把“启动成功”扩展成
所有关机/重启路径正常。关机串口日志为
`artifacts/dualboot-half/linux-second-reboot-bootloader.log`，下一次可读
系统时需检查前一轮 journal，区分 stop job 超时和设备驱动卸载阻塞。

用户补充原文：`Handover signaled, but it already happened`。已对应到
参考内核 `drivers/remoteproc/qcom_q6v5.c:168` 的
`q6v5_handover_interrupt()`，当 handover_issued 已置位时输出错误并
立即返回 IRQ_HANDLED，不是在该分支等待。手机随后已回到 fastboot；
重启实际耗时、重复 IRQ 的 DSP 设备前缀仍待前一轮 journal 确认，
不能只凭最后一条屏幕文字判定阻塞原因。

前一轮 journal 已保存至 `artifacts/dualboot-half/linux-reboot-journal.log`。
重复消息设备为 `qcom_q6v5_pas 5c00000.remoteproc`；PID1 在 monotonic
323.653 s reached reboot/shutting down，journald 在 323.875 s 停止。
已读范围未见 systemd stop-job timeout，平台重启完成前仍延迟。
不要把服务 shutdown target reached 当作硬件复位已完成；问题保留待查。

设备树进一步确认 `5c00000.remoteproc` 为 SLPI（传感器低功耗子系统），
而非仅凭提示猜测的音频 DSP。最新一次软件重启也最终返回 fastboot，
并已再次临时启动 X-Boot；因此属于重启延迟，尚无证据证明永久卡死。
重复交接 IRQ 与该延迟是否存在因果关系仍未证实，不只改日志级别掩盖问题。

## 音量键根因与单字节 SPMI 修复

此前即使 GPIO6/7 的 control/live DT 都有正确的 VIN1 配置，读取仍为 VIN0。
在实际控制台显式执行 `gpio input pmic5` 后，驱动先打印 VIN readback1，
后续寄存器读取又变为0，排除了单纯 DT 缺失。
U-Boot SPMI formatter 的低位为1，而 PMIC arbiter byte count 编码为
长度减1；单字节接口实际发送了两个字节，WDATA 高字节0覆盖相邻寄存器。
写 MODE_CTL(0x40) 会清掉 VIN_CTL(0x41)，写0x44会清掉0x45。

`scripts/keys_patch.py:patch_spmi_single_byte()` 将单字节 command BC 改为0；
`scripts/build.py` 从固定上游输入可复现应用。真实驱动 formatter/read/write
经 MMIO 模型复现旧故障，对 V1/V2/V5/V7、256 个 offset 检验新代码仅发送
一字节、相邻寄存器保留以及 readonly 拒绝；48 项主机检查通过。

新版实机 `xboot keys` 确认 GPIO6/7 VIN=1、RT_STS bit0=1、逻辑 state=0，
松开状态恢复正常；物理按下／菜单上下移动尚待用户验收。
证据 `artifacts/dualboot-half/spmi-fixed-first-state.log`。
新版独立 AOSP 包验证与10项 QEMU交接检查通过，仍未据此宣称固化成功。

临时容器 SHA256：`e7c41af9b67690c2ddfce73580fd4ac19a0b664a07488c4a60d27ed5f6af39f7`。
固化候选 `artifacts/op8-spmi-fixed-persistent/boot_a.img` SHA256：
`bd4c445c16fd11c65a885610f9126ca88a98ce2ed63f8676c451c718c262cbac`；96MiB，AVB footer 为 NONE，依赖当前解锁及已恢复
flags3验证策略，不构成签名可信链。`scripts/install_boot_entry.py` 默认只展示
计划；`--apply` 核对当前序列号、slotA、原厂bootloader、96MiB boot_a、五五
分区容量、完整镜像SHA和已知回退备份。只写boot_a，不自动重启。

## 固化入口安装

`artifacts/device-trial-20261004/boot-entry-121958/result.json` 确认已通过
带身份／容量／哈希保护的安装器写入 boot_a。原96MiB XeinOS boot备份仍在，
recovery、vbmeta、userdata、super与persist在本步骤均未写入。普通 fastboot
reboot后已读到 `ro.boot.xboot=1`，开机完成及两系统固化路径继续验收。

复现构建与默认计划（已存在的输出目录应改用新目录）：

```sh
python3 scripts/prepare_matching_modules.py --running-btf-sha256 5e0bec150a833efbe772b6a393d8382edbbd5d9542f4500e2969711f78d500c3
python3 scripts/prepare_arch_root.py --output artifacts/arch-dualboot-matched
python3 scripts/build.py op8 --jobs 32
python3 scripts/package.py --profile configs/local-op8-dualboot.json --output artifacts/op8-spmi-fixed
python3 scripts/verify.py --output artifacts/op8-spmi-fixed
python3 scripts/prepare_persistent_boot.py --image artifacts/op8-spmi-fixed/xboot-op8-experimental.img --output artifacts/op8-spmi-fixed-persistent/boot_a.img
python3 scripts/install_arch_root.py --root-manifest artifacts/arch-dualboot-matched/manifest.json
python3 scripts/install_boot_entry.py --manifest artifacts/op8-spmi-fixed-persistent/boot_a.manifest.json
```

以上设备安装命令默认只显示计划。不得把本设备已有的BTF实测SHA当作
其他内核构建的设备证据；换内核需重新核对匹配模块、启动配置和分区规划。

普通 fastboot reboot默认菜单启动Android已完整通过，`boot_completed=1`、
`ro.boot.xboot=1`、slot_a、静音HALdefault，108.7秒；证据
`artifacts/dualboot-half/persistent-android-success.json`。
随后两次普通入口均未枚举X-Boot USB控制台，Android仍默认启动；因此
固化Android路径已验证，固化USB控制台和固化Linux选择路径尚未通过。
临时fastboot boot同版仍可用USB。正在核对PHY冷初始化的电源/clock缺失，
不能把两套系统分别经临时镜像开机写成固化后两系统已验证。

用户已在 SPMI 修复版临时菜单确认音量键可以切换，实体按键验收通过。
同时报告切换时撕裂／闪屏，已委派菜单绘制修复，尚未宣称显示体验通过。

## UI 返回、图标及 PHY 新候选边界

用户确认实体音量键可切换，但全屏清空／重画造成闪屏；已改为离屏合成后
只提交旧／新条目，并只局部更新倒计时，一次sync。新增六类同线宽原生矢量
图标及显式语义role API，校准图标中心与文字capheight中心，纯C canvas与
硬件adapter分离；可移植契约见 `docs/MENU_RENDERING.md`。

用户报告查看可用系统后进入终端无法返回。已新增最外层 `xboot menu` 循环，
检查／列表操作显示匹配风格结果页，Power/Enter/Esc返回并暂停自动启动；
Console/Exit明确退出到终端，并提示 `run menucmd`。实际ARM64 QEMU中36次
正常／损坏FIT结果返回及Console退出通过，证据
`artifacts/qemu/menu-flow-results.json`。此为模拟器验证，界面仍需手机验收。

首个PHY冷初始化候选 `artifacts/op8-usb-menu-final/` 临时测试未枚举USB，
尚未固化；当前boot_a仍为已验证Android的SPMI版本bd4c445...。真实provider
复核发现PM8150表缺ldo2/5/12，SM8250参考clock是stub，前一次只按compatible
判定“支持”的结论错误。正在补实际绑定、clock投票和失败诊断，同时让USB
初始化失败不破坏按键／显示console mux。不得把此次候选与已固化可用版混淆。

## 统一图标与资源整合版（待真机验证）

`artifacts/op8-ui-icons-provider-final/xboot-op8-experimental.img` 已完成 32 线程
OP8／QEMU 构建，56 项主机测试、10 项 ARM64 交接和 36 次检查／列表返回通过。
AOSP mkbootimg／unpack_bootimg 独立核对及 SHA256SUMS 通过。临时容器 SHA256：
`d9974bc33e64eea37a57381343b8cd3ebf46899004e43d0307208d1a7e80fdeb`。

同源可固化容器为 `artifacts/op8-ui-icons-provider-persistent/boot_a.img`，
96 MiB、AVB NONE footer 独立核验通过，SHA256：
`2a1049927564cca71b72ec9db5a6e523129ead754749292636c1f319c32f62aa`。
安装工具默认计划已核对；此候选尚未临时启动或刷入，boot_a 仍保持上一可用版。
USB provider 改动的真实 RPMh ACK、普通入口枚举和显示撕裂效果都需手机实测。
单文件编译曾遗漏 `clear_bit` 链接依赖，现改为 U-Boot 内联 `generic_clear_bit`，
整机链接已通过。新图标保持红橙黑主色，图标列、文字中心和右侧箭头统一对齐。

```sh
python3 scripts/build.py op8 --jobs 32
python3 scripts/package.py --profile configs/local-op8-dualboot.json --output artifacts/op8-ui-icons-provider-final
python3 scripts/verify.py --output artifacts/op8-ui-icons-provider-final
python3 -m unittest discover -s tests -v
python3 scripts/build.py qemu --jobs 32
python3 scripts/qemu_smoke.py
python3 scripts/qemu_menu_smoke.py
```

以上打包输出已存在，重新打包应选新的 artifacts 目录。

## 新 provider 候选临时串口验收

用户手动返回 bootloader 后，已临时启动 `d9974bc...` 新整合版。
fastboot boot 成功，10.0 秒枚举 `/dev/ttyACM0`；`xboot usb-state` 实际命令返回
ACM initialization status=0、PHY stage=9 initialization status=0。
QSCRATCH 保存 general=4/hs=10000000/ss=0，运行 general=d/hs=10100000/ss=01000000。
证据位于 `artifacts/device-trial-20261004/ui-provider-133502/`。
已执行 `setenv xboot_menu_delay -1; run menucmd` 返回新菜单，暂停自动启动。
新图标、局部刷新和返回流程等待用户验收；该证据仅为临时启动，未固化，
尚不能证明普通开机的 USB 冷初始化或固化 Arch 选择路径。

## 新版固化与普通入口 USB 验收

用户明确要求“固化”，已通过固定设备、解锁状态、slot A、96 MiB boot_a、
五五分区容量及镜像哈希检查，仅刷 boot_a；发送 2.648 秒、写入 0.267 秒。
证据：`artifacts/device-trial-20261004/boot-entry-134316/result.json`。
随后 `fastboot reboot` 正常启动固化镜像，10.5 秒枚举 USB CDC 控制台，
`xboot usb-state` 显示 ACM error=0、PHY stage=9/error=0，实际命令通过。
证据：`artifacts/device-trial-20261004/persistent-provider-134344/`。
已通过 RAM 环境变量暂停本次自动启动并返回新菜单，便于用户查看。
这证明普通 boot_a 入口的 USB 可用，但不是断电冷启动或完整两套 OS 验收。

## Android 慢启动日志审计

按用户要求只读抓取本次 ADB 日志，boot_id 和配置见
`artifacts/device-trial-20261004/android-boot-audit-143333/`。
当前 `sys.boot_completed=1`、`ro.boot.xboot=1`，PHY stage=9/error=0、ACM error=0，
静音音频 primary=default。内核开始至 Android 完成启动约 78.378 秒，
不包含 X-Boot 菜单等待。早期 logcat 因系统对时出现负 monotonic 数字，
早期里程碑应使用 boot_progress 事件内部的 uptime 毫秒，不能直接相减负数。

两段明确等待：SoundTriggerMiddlewareService 在 12.166 秒启动，47.201 秒
结束，耗时 35035 ms。system_server 连接 HIDL SoundTrigger，init 每秒报告
找不到 `android.hardware.soundtrigger@2.0::ISoundTriggerHw/default` 的
ctl.interface_start，最终 getProperties_2_3 返回 -19。静音诊断音频配置
与声明／实现不匹配是待验证的关联，不能为缩短时间开启声音。

WMS 在 48.232 秒请求启用屏幕，到 78.239 秒明确记录
`BOOT TIMEOUT: forcing display enabled`，随后停止 bootanim 并完成启动。
对应 WindowManagerService 的 30 秒 BOOT_TIMEOUT；不是已证明的动画播放时长。
源码显示该分支等待系统装饰窗口绘制，具体卡在壁纸／锁屏／哪个窗口尚未确定。
当前日志中 ImageWallpaper 在 48.468 秒建立 surface，但没有相应早期完成证据；
壁纸是线索而非已证明根因。没有修改窗口超时或关闭壁纸检查来掩盖问题。

本次 logcat 中 FATAL EXCEPTION、ANR in、Fatal signal 和 watchdog killing
system_server 均为 0；这只说明抓取到的本次日志未见这些崩溃。
直接 dmesg 被 shell 权限拒绝，logcat 已包含早期 kernel/init 记录。
未执行设备配置更改或重启，完整原始日志、筛选日志及 findings.json 已保存。
