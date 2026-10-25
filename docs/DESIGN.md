# 启动设计

X-Boot 0.1 以原厂 ABL 作为前一级，在 Android v2 容器的 kernel 字段放 gzip
`u-boot-nodtb.bin`，ramdisk 字段放 FIT 多 OS 启动包，DTB 字段放 OP8 控制树。
不替换 XBL、ABL、TrustZone 或 GPT。后续真机试验与原型设计的状态差异见
`XEINOS_INTEGRATION.md`；完整匹配系统及救援镜像的恢复均依用户明确授权。

XeinOS 配套配置改用 `abl_shell=android`：外层保留原 boot 的完整厂商 DTB
集合，ABL 照常选择和应用已安装 DTBO；内部追加独立 U-Boot 控制树。早期
运行时桥接导入固件提供的 RAM、initrd、reserved-memory 和显示缓冲区。
菜单及电源键已由用户真机确认，音量键修复待复测。

底座固定在 U-Boot `127a42c7257a6ffbbd1575ed1cbaa8f5408a44b3`。
构建脚本只向该工作副本加入命令、菜单品牌和 incoming initrd 的 LMB 保护。
OP8 输出禁用 fastboot 刷写、DFU、USB 大容量存储、持久环境和 EFI capsule 更新。
菜单的 Fastboot 项（`bootmenu_5` → `xboot fastboot`）返回**原厂 ABL 的 fastboot**：
它按主线 OP8 树的取值（`qcom,pm8998-pon`，GEN2 reason shift=1，
`mode-bootloader = 0x2`）对 PMIC PON 的 `SOFT_RB_SPARE`（PON base `0x800`+`0x8f`，
`bits[7:1]`）做一次读改写，再热复位。ABL 随后的启动模式由该 PON 暂存位决定，与
Linux `reboot bootloader` 的机制相同。这只写一个 PMIC 寄存器，**不写分区、不改
A/B 元数据、不碰持久存储**。真机验证（2026-10-05）：固化后选择 Fastboot 项**未能进入
原厂 fastboot**，即本机原厂 ABL 未采用该 PON 编码，`xboot fastboot` 当前不可用、标记
未解决（无法区分是 PON 写入未执行还是 ABL 不认该编码）。最坏情况只是普通重启回 X-Boot，
未写任何分区。X-Boot 自带 fastboot gadget（`CONFIG_USB_FUNCTION_FASTBOOT`）仍未启用。
保留 UFS 驱动作为底座能力，但当前 X-Boot 从内存 FIT 引导，不主动扫描磁盘。
没有实现文件系统安装器、切槽、更新器或分区操作。

## OP8 入口与内存

OP8 构建将 U-Boot 链接基址设为 `0x80080000`，在标准 ARM64 Image header 中
得到 `text_offset=0x80000`，避免通用 qcom 配置 `TEXT_BASE=0` 导致 offset 下溢。
位置无关启动代码允许 ABL 将镜像放到另一处有效地址。

Linux DTB 原始 `/memory` 是大小为零的模板，由 ABL 填入实际 RAM banks。打包器
拒绝在控制树里冻结已有设备的 RAM map。只改变控制树的 model、simple framebuffer
状态、`cont_splash` symbol 和过期 `/chosen` 属性；Linux 用原始、独立 DTB。
控制树 framebuffer 为已有 OP8 DTS 中的 `0x9c000000`、1080×2400，并非 Pro 面板。
后续厂商外层配置已确认能显示菜单，不能把此结果泛化为原控制树外层配置也
兼容原厂 DTBO。

进入全局 LMB 分配前保留 ABL 的 initrd 范围，防止晚期初始化覆盖 FIT。
`xboot discover` 从 `/chosen/linux,initrd-start/end` 读取启动包，拒绝越界、超过
96 MiB 或机型不匹配的包。手动加载的包也会保护其内存范围。

`xboot probe` 汇总只读状态：`/chosen` 的 `bootargs`/initrd、RAM banks、sysreset 与
watchdog 驱动、关键 compatible 节点、framebuffer 参数与 PMIC PON 寄存器，用于定位
fastboot、A/B、复位与显示问题。`xboot fastboot` 写入 PON spare 后会回读并报告是否
与写入一致，以区分“未写入”和“ABL 不采用该字段”。

2026-10-12 源码更新增加 `xboot recovery` 与会话设置页：默认系统、倒计时、quiet、
上次选择及图形开关。设置仅驻留 RAM，不写持久化环境。fastboot/recovery 改用
`wdt_expire_now()`，因为 `wdt_reset()` 只是喂狗；PON 回读不一致即拒绝复位，失败时
尝试恢复旧原因。本轮仅主机检查，不能据此认定 vendor 模式已修好。
详细边界、持久化方案与下一步功能见 [源码检查记录](HOST_REVIEW_20261012.md)。

每个入口必须提供 kernel、ramdisk、fdt 三个内嵌数据节点，各自带一个不可忽略的
SHA-256。拒绝外置 data-offset/data-position、缺失 hash 和损坏 payload。
内核解压目标与 ramdisk/FDT 从 LMB 分配，不使用其他机型抄来的固定目的地址。
检查 ARM64 header、尺寸、text_offset 和小端标志后，通过 U-Boot `booti`
执行内存修订、缓存和设备清理，传递 x0=FDT、x1–x3=0。额外屏蔽全部 DAIF；
若同 EL 交接，U-Boot 的普通路径不会经过重新设置屏蔽位的 `eret`。

## Android

打包器仅接受 header v2，并显式选择 DTB 与 DTBO 索引。当前本地配置使用保存的
XeinOS boot、F74 DTBO、DTB 6 和 DTBO 17，索引依据同一 IN2010 的历史启动参数。
`fdtoverlay` 离线合并，控制树与 Android 树各自独立。原厂树的通用 Kona compatible
前追加 OP8 标识供运行时检查；这一标识来自明确配置，并非自动硬件识别。

入口固定 Android 槽 A；源 ABL 必须报告 `androidboot.slot_suffix=_a` 和
`androidboot.verifiedbootstate=orange`。当前原型不切换 A/B，不选择另一槽 vendor。
使用保存 boot header 中的系统参数，并追加 ABL 的 `androidboot.*` 动态参数；排除
旧 mode、startupmode、recoveryreason、slot 和 DT 索引。最终 mode 固定 normal，
slot 固定为已核对值，避免把恢复模式传进 Android。

尚未实现 Android AVB 验证、防回滚、Keymaster 启动信任参数、完整 BCB/recovery
状态机、vendor 固件资源准备及 runtime DT 属性的完整转交。更换到 U-Boot 会退出
原厂 UEFI 环境，Android 下游内核对 SCM、远端处理器及已有硬件状态的依赖仍需
真机检查。FDT 合并成功和 kernel handoff 成功均不能证明 Android 实际开机。

## Linux 与存储共存

新 `/init` 使用现有 ARM64 initramfs 中的工具，禁用原脚本的自动 USB 配置和标签
选择。只有命令行 `xboot.root=PARTUUID=<完整 GPT UUID>`、文件系统标签
`xboot-linux-root`、根目录 `/etc/xboot-root` 内容 `oneplus,instantnoodle` 三项
匹配才继续。先 `ro,noload` 挂载检查标记，再卸载并正常读写挂载，最后 switch_root。
不设置 PARTUUID 时不选择或挂载任何 root block device。

不能把两个 A/B 槽理解成两份 userdata；Android 的 userdata、metadata 均为共享。
当前电脑上的旧 Arch 根镜像/过去刷入 userdata 的办法不能直接用于共存部署。
后续需要单独的 Linux 分区、准确的模块版本，以及避免 Android OTA 覆盖
X-Boot 的更新策略。具体布局设计见 `DUAL_BOOT_PARTITION_PLAN.md`，当前未
执行重新分区或安装 Linux root。恢复 XeinOS 后已按另行授权重建 Android 数据区。

## 参考

- [U-Boot Qualcomm phone bring-up](https://docs.u-boot.org/en/latest/board/qualcomm/phones.html)
- [U-Boot Qualcomm ABL boot containers](https://docs.u-boot.org/en/latest/board/qualcomm/board.html)
- [U-Boot Android image and DT handling](https://docs.u-boot.org/en/latest/android/boot-image.html)
- [ARM64 Linux boot protocol](https://docs.kernel.org/arch/arm64/booting.html)
- [AOSP boot image headers](https://source.android.com/docs/core/architecture/bootloader/boot-image-header)
- [EDK2 MSM](https://github.com/edk2-porting/edk2-msm)：核对时只有 instantnoodlep 配置，
  未拿 Pro 平台当 OP8 使用；下载副本仅用于参考。
