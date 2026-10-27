# 第三系统 Windows ARM64：UEFI 接入边界

2026-10-27，按相邻 `Windows-OP8` 的实机／模拟器证据更新设计记录。
当前 X-Boot 支持 Android、Linux 两个角色；没有加入可启动的 Windows 菜单项，
没有安装 Windows 或修改 GPT。实验性独立 firmware 命令已在 RAM 候选完成
X-Boot → UEFI → 1 MiB 载荷 CRC 验证，见 [交接里程碑](FIRMWARE-HANDOFF-20261027.md)。
手机 Windows/WinPE 仍未启动，也未验证 UFS 读取后的固件交接。

## 可采用的链路

```text
原厂 ABL
  └─ X-Boot 统一菜单及独立文件校验
       ├─ android.itb → Android 内核 → 现有 Android 系统
       ├─ linux.itb   → Linux 内核   → 现有 Linux 根分区
       └─ UEFI 固件文件（RAM 交接已验证）→ BootShim/专用交接 → OP8 Mu/EDK2
                                                   └─ ESP / bootmgfw.efi
                                                        └─ winload.efi → Windows ARM64
```

第三个文件可以独立维护，但它主要承载 UEFI 固件，不是完整 Windows 系统。
Windows 的 EFI 启动文件、BCD、Windows 根文件系统和驱动还需要自己的存储与安装方案。
暂不改变现有两系统文件布局；新增物理 Windows 分区不是本方案已授权或已完成的动作。

Windows 需要足够的 UEFI 服务、ACPI/SMBIOS 等平台描述和 Windows 驱动。
理论上可以在其他固件中实现这些契约；对当前 OP8 工程，更实际的是复用已有的
Mu/EDK2 平台端口，由 X-Boot 链式启动它。仅启用 U-Boot EFI_LOADER 或 bootefi，
不代表当前设备已满足 Windows 启动条件。

## 相邻 Windows-OP8 实际状态

依据 `Windows-OP8/docs/BRINGUP-20261026.md`、
`Windows-OP8/docs/WINPE-RAM-20261027.md` 和该工程本地提交 `2d67a7b`：

- 有 instantnoodlePkg、BootShim、Mu/EDK2 构建树与 IN2010 固件来源清单。
- ABL → guarded BootShim → SEC → DXE → GraphicsConsole → 上游 HelloWorld
  EFI 应用的加载、运行和返回已在 OP8 实机通过。UEFI Shell／存储／USB 仍未通过。
- 已捕获实际 ABL FDT/initrd/DRAM。改 ramdisk_addr 头字段没有改变实际落点；
  约 629 MiB 的 WinPE 不可直接塞入原厂约 256 MiB 的 Kernel 装载窗口。
- 手机 UEFI 已核对 35 条排除范围（含 12 个完整动态分配窗口），未解析项为 0；
  在物理 `0x200000000` 添加 1 GiB 高位 RAM，并通过其中 256 MiB 的实际分配、
  写入、缓存清理失效、读回验证和释放。不是整机稳定性或 P0 修复证明。
- 固定版本的开源 ARM64 wimboot 与本地 WinPE 已在 QEMU 中进入命令行，
  实际确认版本 `10.0.26100.9457`、架构 ARM64；手机 WinPE 仍未启动。
- ACPI DSDT 仍从 kebab/8T 起步，部分标识占位，面板、触摸、电池等不能据此认定适配完成。
- 10 月 12 日试机包绑定的是旧 boot_a 备份，不能直接当作当前 10 月 26 日的回退包。
- 上述是本地已有记录，不是对社区支持现状的最新完整调查。

## 仍需独立的 firmware 角色和所有权交接

现有 `src/xboot.c:xb_boot()` 明确检查 Linux ARM64 Image 的 text_offset、image_size、
flags、内核/ramdisk/DTB 三项及系统角色；独立文件发布器和绑定器也只接受两个已验证角色。

本地 Mu `BootShim/BootShim.S` 在启用内核头时，把 `FD_BASE` 填入 text_offset、
把 `FD_SIZE` 填入 image_size，flags 为 0。当前配置 FD 为
`0x9fc00000..0x9fefffff`（3 MiB）。这会违反现有加载器的 offset <= 2 MiB、
flags bit3 等校验；BootShim+FD 的原始长度也大于单独的 FD_SIZE。
因此不能靠把 FIT 角色改名或放宽 Android/Linux 校验来接入它。

相邻 Windows 工程现有 `prepare-firmware-payload.py` 可生成另一种独立 firmware
Image：text_offset=0x80000、image_size=4 MiB、flags bit3，完整包括垫片及 FD。
它保留原 ABL 头配方，通过 13 项 ARM64 合成执行检查，并已从 X-Boot 在 OP8
完成基础 UEFI 与 1 MiB 载荷交接验收；仍不是手机 WinPE 启动。
这个明确的 ARM64 交接配方允许复用底层缓存／DMA 清理与 booti 跳转机制，
无需放宽现有 Image 检查。但配置身份、外部大载荷验证及内存所有权仍必须走
独立 firmware 命令，不能复用两个 OS 的状态记录与启动参数语义。

BootShim 会把 FD 复制到固定目标地址并跳转。新增路径需分别核实：

1. SEC/BootShim 的寄存器、异常级别、MMU/cache、设备树输入和实际入口契约。
2. 在所有存储 DMA／LMB 分配前保护固件固定目标范围、原固件保留区、framebuffer、
   引导器自身及原载荷；明确复制重叠和缓存维护，继续保留 CPU P0 缓解区。
3. X-Boot 退出 UFS/USB 后，UEFI 驱动能否重新初始化；已有 Android/Linux 通过
   不能替代 UEFI 驱动重初始化验收。
4. 以有版本的 payload 类型区分 OS 内核与 firmware；角色可以叫 Windows，
   交接类型应标识 UEFI 固件，不要求伪造无意义的 ramdisk 或 Linux 头。
5. 保持原 Android/Linux 严格校验及嵌入救援；固件认证、变量存储和恢复路径单独审查。

## 当前推进顺序

- 已安装的 Android/Linux 独立文件与记忆选择验收完成，保持现有部署不动。
- 用户优先进入 WinPE，UFS 与充电可以后置。接下来实现受绑定、哈希和 LMB 保护的
  大文件预载，再将实际 FAT/WinPE 载荷与 FDT 交给 UEFI；不走 ABL 的大 initrd 路径。
- 将已通过的 UEFI 大内存诊断扩展为所需的分配与载荷生命周期管理，接入标准
  RAM disk/FAT、必要 ACPI/SMBIOS/运行时服务，再执行手机 WinPE 测试。
- 独立 firmware 命令的实机交接已通过，第三条菜单仍待实际 WinPE 启动验证后再加入。
- 后续再准备 Windows 安装、存储和驱动验收。进入 UEFI、进入 WinPE、进入桌面、
  获得可用 GPU/网络/触摸/充电是不同里程碑，不能互相替代。

参考：[微软 SoC 平台 UEFI 要求](https://learn.microsoft.com/en-us/windows-hardware/drivers/bringup/uefi-requirements-that-apply-to-all-windows-platforms)、
[Windows ACPI 表](https://learn.microsoft.com/en-us/windows-hardware/drivers/bringup/acpi-system-description-tables)、
[UEFI 启动文件与 BCD](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/bcd-system-store-settings-for-uefi?view=windows-11)。
