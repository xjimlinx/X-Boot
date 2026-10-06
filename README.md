# X-Boot

面向 **OnePlus 8 / instantnoodle / IN2010 / SM8250** 的 Linux、Android
多系统二级引导实验。品牌为 **X-Boot**，底座固定为 U-Boot v2026.01。

**两套系统已通过 X-Boot USB 控制台实际启动：XeinOS 完成开机，Arch 进入
Plasma 桌面，触摸模块自动加载且 BPF/BTF 加载错误已消除。** 五五分区已部署，
Android 与 Linux 独立数据空间各约 109.90 GiB。美化菜单和 USB 命令收发已实测，
旧版 USB 停止崩溃已修复，停止后重新枚举也通过。

boot_a 已固化菜单、USB 控制台和 LPI 音频时钟修复。普通重启后 XeinOS
完成启动，内核至系统完成约 16.2 秒；缓存主题初始化已消除界面绘制等待。
Android 强制静音已关闭，原生 Kona 声卡与音频 HAL 正常；F74 喇叭的 31 处
输出接口映射已最小整合，音质仍待试听。persist 未写入。

Arch 固化入口、Linux 重启延迟与重复 DSP handover 仍待验证或修复；
新版菜单显示效果等待用户确认。具体证据、操作历史及参考 ELF 审计记录见
[当前部署记录](docs/DUALBOOT_DEPLOYMENT_20261004.md) 与
[触摸审计](docs/ARCH_TOUCH_AUDIT_20261004.md)。

```text
Qualcomm ROM → 原厂 XBL / TrustZone → 原厂 ABL
                                        ↓ Android header-v2
                                     X-Boot
                                  Linux / Android 菜单
                                    ↓ 验证 FIT 负载
                          ARM64 Image + initramfs + 独立 DTB
```

已实现编译进引导程序的 `xboot` 命令、实体按键/控制台菜单、Linux/Android 两个
入口、ABL initrd 中的 FIT 发现、机型与边界检查、逐负载 SHA-256 校验、动态内存
分配、gzip 内核解压，以及通过 `booti` 的 ARM64 内核交接。Android 要求 ABL
报告解锁的 `orange` 状态，且入口槽位与 ABL 当前槽一致；X-Boot 不改 A/B 元数据。
SHA-256 提供完整性检查，本原型没有实现签名验证、AVB 信任链或防回滚。

OP8 镜像包含现有主线 Linux 内核和保存的 XeinOS boot 负载，Android DTB/DTBO
索引由固定输入配置明确指定。Linux 早期 `/init` 只接受明确 PARTUUID、
`xboot-linux-root` 标签及 `/etc/xboot-root` 标记。当前五五配置已部署独立
`linux_root`；通用默认配置未指定根分区，不能直接代替设备部署配置。

在本机复现：

```sh
make op8                     # 编译 ARM64 OP8 引导程序
make bundle                  # 核对本地固定输入，生成实验镜像
make test check              # 解析器回归与语法检查
make smoke                   # 编译 QEMU 版本，验证真实引导程序的交接路径
python3 scripts/verify.py      # 与 AOSP 打包/解包工具独立核对
python3 scripts/linux_smoke.py # 同一真实 Linux 内核在 QEMU 到达 PID 1
```

需要 Python 3、python-libfdt、make、GCC、aarch64-linux-gnu-gcc、binutils、
dtc/fdtoverlay、bison、flex、OpenSSL 开发库、SWIG、QEMU aarch64。
`scripts/build.py` 在缺少依赖源码时只下载到 `external/u-boot`，随后核对固定提交。
构建输出仅位于 `build/`、`artifacts/`。`configs/local-op8.json` 依赖当前电脑上的
兄弟目录，换电脑需提供相同哈希的输入或建立明确的新配置。

主要产物：

- `build/op8/u-boot-nodtb.bin`：X-Boot 引导程序，不含构建工具使用的通用板级 DTB。
- `artifacts/op8/xboot-op8-experimental.img`：约 45.4 MiB、header-v2 的实验容器，
  **无 AVB footer，未通过手机启动验证，不是可直接固化的成品**。
- `artifacts/op8/xboot.itb`：Linux/Android 负载及 SHA-256。
- `artifacts/op8/manifest.json`、`SHA256SUMS`：输入身份、输出哈希与验证边界。
- `artifacts/qemu/results.json`、各用例日志：模拟器验证结果。使用的是专门的
  ARM64 测试负载，并未在模拟器中运行真正的 Android/Linux 用户空间。
- `artifacts/qemu-linux/results.json`：额外运行同一真实 Linux 内核与 initramfs 到 PID 1，
  使用禁用 GPIO/RTC 的 QEMU virt 设备树；没有 root 磁盘或 Android 用户空间。

[仓库用途](docs/REPOSITORIES.md) · [设计与 OP8 适配边界](docs/DESIGN.md) ·
[验证记录](docs/VALIDATION.md) · [静态审查与修复](docs/STATIC_CHECK.md) ·
[XeinOS + Linux 分区规划](docs/DUAL_BOOT_PARTITION_PLAN.md)

2026-10-04 已重新构建修复后的代码并完成 19 项主机、10 项 QEMU 与真实 Linux
PID 1 验证，另生成与 F74 官包负载配套的独立实验容器，见
[多启动器试运行记录](docs/TRIAL_20261004.md)。该阶段尚未进行真机验证。

随后按用户授权尝试了真机菜单临时启动，并新增保留厂商外层 DTB 的
[XeinOS 配套适配](docs/XEINOS_INTEGRATION.md)。用户确认菜单可见，电源键有效，
音量键不响应；选择 Android 后显示 Starting kernel，再返回 fastboot。
该次手机用户空间仍为 F74，尚不能据此判断匹配 XeinOS 分区的完整启动结果。

新增代码按 GPL-2.0-or-later 发布。U-Boot、现有内核及 initramfs 内的工具保持各自
许可证；固定来源见 `upstream.lock.json` 与构建 manifest。生成的 Android 负载和
第三方二进制不纳入 Git，也不代表获得了重新分发这些文件的许可。

菜单的配色、原生矢量图标、字体与布局均位于独立的纯 C canvas 层；图标按明确的
语义角色选择，不解析命令或机型。新平台只需实现 framebuffer、输入与呈现适配，
可复用同一套界面及局部刷新规则，见 [菜单渲染与迁移契约](docs/MENU_RENDERING.md)。

> **协作通知**：用户正在刷写安卓内核，`boot` 槽与打包产物会变；其他 agent 仍在使用
> **旧 X-Boot**。期间请勿并发设备操作或重建 `boot` 镜像。见 [NOTICE](NOTICE.md)。

## 当前基线（2026-10-07）

最新基线在分支 `feature/menu-design-tool`（HEAD `a0d7aba`），`main` 仍是初始快照。
行为变更、已知失败（`xboot fastboot`）、A/B 槽、`boot` 分区内容、烧写方式和编辑器
打包流程见 [基线交接](docs/BASELINE_HANDOFF.md)。设备操作需用户明确授权。
