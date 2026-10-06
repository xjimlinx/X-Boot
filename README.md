<h1 align="center">X-Boot</h1>

<p align="center">
  可移植的 <b>Linux + Android 多系统二级引导器</b> ·
  当前主要面向 <b>OnePlus 8 (SM8250 / instantnoodle)</b> · 规划中：NX569J 等更多设备
</p>

<p align="center">
  <img alt="license" src="https://img.shields.io/badge/license-GPL--2.0--or--later-blue">
  <img alt="devices" src="https://img.shields.io/badge/devices-OP8%20%C2%B7%20NX569J%20(planned)-brightgreen">
  <img alt="base" src="https://img.shields.io/badge/base-U--Boot%20v2026.01-orange">
  <img alt="status" src="https://img.shields.io/badge/status-experimental-yellow">
</p>

<p align="center">
  <img src="docs/images/menu.png" width="30%" alt="启动菜单"/>
  <img src="docs/images/transition.png" width="30%" alt="启动过渡页"/>
  <img src="docs/images/result.png" width="30%" alt="信息结果页"/>
</p>

X-Boot 是一个基于 **U-Boot v2026.01** 的二级引导器：它被原厂 ABL 当作 Android boot
镜像加载，随后接管启动流程，**校验 FIT 负载并让用户在 Linux 与 Android 之间选择**。
界面由纯 C 的 framebuffer canvas 渲染，带原生矢量图标、抗锯齿字体与局部重绘；同一套
渲染代码在主机上生成预览，也可在网页设计器里实时调整并打包成可烧写镜像。

它**不是专为 OP8 编写的专用引导器**：当前以 OnePlus 8 (SM8250) 为首要目标并已完成
真机验证，但菜单渲染、打包工具与负载交接均有清晰的迁移边界，后续会加入更多设备
（见 [路线图](#路线图)）。

> **只读原型**：不做签名/AVB 验证、防回滚或信任链；不修改 A/B 元数据、不写分区。
> 相关行为与边界见 [设计](docs/DESIGN.md) 与 [验证](docs/VALIDATION.md)。

## 启动链路

```mermaid
flowchart TD
    P[Qualcomm ROM / PBL] --> XBL[原厂 XBL / TrustZone]
    XBL --> ABL[原厂 ABL]
    ABL -->|Android header-v2| XB["X-Boot (U-Boot)"]
    XB --> DISC["xboot discover：从 /chosen 取 FIT"]
    DISC --> MENU{{"图形菜单 + 倒计时"}}
    MENU -->|1 Android / XeinOS| A["校验 SHA-256 → booti → Android 内核"]
    MENU -->|2 Linux / Arch| L["校验 SHA-256 → booti → Linux 内核"]
    MENU -->|Verify / Systems| R["信息结果页"]
    MENU -->|Console| C["U-Boot 救援控制台"]
    MENU -->|Fastboot / Reboot / Shutdown| S["命令（见下）"]
```

X-Boot 不替换 XBL/ABL，而是作为 A/B 槽里的 boot 镜像被加载；`boot_a/boot_b` 里除了
X-Boot 本体，还内嵌 `xboot.itb`（Android 与 Linux 两套 kernel/ramdisk/dtb）和控制树。

## 菜单与命令

`src/xboot.env` 定义菜单项及其实际执行的命令：

| # | 菜单 | 命令 | 说明 |
|---|------|------|------|
| 1 | Android / XeinOS | `xboot boot android; pause` | 需 ABL `orange` 解锁且槽位一致 |
| 2 | Linux / Arch | `xboot boot linux; pause` | 独立 `linux_root` |
| 3 | Verify boot bundle | `xboot menu-check` | 校验 FIT 各负载 SHA-256 |
| 4 | Available systems | `xboot menu-list` | 列出可用系统 |
| 5 | Console | `xboot menu-console` | 进入 U-Boot 救援控制台 |
| 6 | Fastboot | `xboot fastboot; pause` | 返回原厂 fastboot（**当前失败，见下**） |
| 7 | Reboot | `xboot reboot` | 硬件复位 |
| 8 | Shutdown | `xboot shutdown` | 关机 |
| 0/Esc | Return to console | — | 退出菜单 |

> 状态（2026-10-07）：**Reboot 与 Shutdown 真机验证可用**；`xboot fastboot`
> **真机未能进入原厂 fastboot，未解决**；Android/Linux 交接与旧版一致。

## 快速开始

需要 Python 3、`python-libfdt`、make、GCC、`aarch64-linux-gnu-*`、dtc、bison、flex、
OpenSSL、SWIG、QEMU aarch64。

```sh
make op8            # 编译 ARM64 OP8 引导程序 → build/op8/
make test check     # 主机单元测试 + 语法检查
make smoke          # QEMU 版本，验证真实引导器的交接路径
make bundle         # 由固定输入生成实验镜像 artifacts/op8/
make preview        # 打开网页设计器（实时调整菜单并打包）
python3 scripts/verify.py       # 与 AOSP 打包/解包工具独立核对
python3 scripts/linux_smoke.py  # 同一真实 Linux 内核在 QEMU 到达 PID 1
```

`scripts/build.py` 在缺少依赖源码时只下载到 `external/u-boot`（已 gitignore），随后核对
固定提交；所有输出只落在 `build/`、`artifacts/`。

## 烧写

1. `make op8` → `build/op8/u-boot-nodtb.bin`
2. `python3 scripts/package.py --profile <cfg> --output <dir>` → `xboot-op8-experimental.img`（header-v2，无 AVB）
3. `python3 scripts/prepare_persistent_boot.py --image <exp> --output <dir>-persistent/boot_a.img`（96 MiB，带 AVB footer）
4. 设备进原厂 bootloader 后：`fastboot flash boot_a <镜像>`（防回退则 `boot_a`+`boot_b` 都刷）

网页设计器的「构建可烧写镜像」会自动完成 1–3 并给出下载与命令；刷写需自行执行。

## 网页设计器

`tools/menu_preview.py` 编译真实的 `src/xboot_menu_canvas.c`，提供三栏设计工具（顶栏
场景/缩放/构建，左栏图层，中栏画布，右栏属性）：拖动画面切换选中项、逐项改高度/名称/
图标、调颜色/字体/显隐，并显示每个条目的真实命令。点「构建可烧写镜像」即烘焙进固件
（生成 `src/xboot_theme_generated.h`，gitignore），重新编译打包并给出下载。

## 目录

```
src/                  引导器与菜单渲染（C）；xboot.env 为默认菜单/环境
scripts/              构建、打包、安装、验证与设备试运行工具
tests/                主机单元与冒烟测试
tools/                网页设计器 + host 驱动 + 主题烘焙
initramfs/ rootfs/    Linux 早期 init 与根系统叠加
configs/              OP8 打包 profile（含五五双系统）
docs/                 设计、验证、部署与交接文档
```

## 文档

- [基线交接](docs/BASELINE_HANDOFF.md) · [协作通知](NOTICE.md) · [待办](TODO.md)
- [设计](docs/DESIGN.md) · [验证](docs/VALIDATION.md) · [菜单渲染契约](docs/MENU_RENDERING.md)
- [双系统部署记录](docs/DUALBOOT_DEPLOYMENT_20261004.md) · [分区规划](docs/DUAL_BOOT_PARTITION_PLAN.md)
- [仓库用途](docs/REPOSITORIES.md) · [USB 控制台](docs/USB_CONSOLE.md)

## 已知与边界

- `xboot fastboot` 未能进入原厂 fastboot（原厂 ABL 依据 PMIC PON 重启原因判断，不读 misc
  BCB）；Reboot/Shutdown 可用。
- “重启回到旧 X-Boot”的成因未定论：可能 A/B 重试回退，也可能是并发刷写覆盖镜像。
- 未实现签名验证/AVB/防回滚；真机验证为部分完成，细节见验证与部署记录。

## 路线图

X-Boot 是可移植的多系统引导器，**不是单机型专用**。

- [x] **OnePlus 8 / SM8250**：图形菜单、USB 控制台、Linux/Android 交接、五五双系统（真机验证）。
- [ ] **NX569J**（下一个目标设备）：移植框架 + 设备适配（framebuffer、输入、引导负载、打包 profile）。
- [ ] **通用化**：新设备只需实现显示/输入/负载适配，即可复用菜单渲染与网页设计器。
- [ ] 修复 `xboot fastboot`；定位 A/B 回退成因；完善设计器的烘焙/打包。

完整待办见 [TODO](TODO.md)。

## 许可

新增代码按 **GPL-2.0-or-later** 发布。U-Boot、现有内核及 initramfs 内工具保持各自许可证；
固定来源见 `upstream.lock.json` 与构建 manifest。生成的 Android 负载与第三方二进制不纳入
Git，也不代表获得再分发许可。
