# 第三系统 Windows ARM64：UEFI 接入边界

2026-10-26，只读核对相邻 `Windows-OP8` 后的设计记录。
当前 X-Boot 支持 Android、Linux 两个角色；没有加入可启动的 Windows 菜单项，
没有启动 Windows/UEFI 候选、安装 Windows、修改 GPT 或改动相邻工程。

## 可采用的链路

```text
原厂 ABL
  └─ X-Boot 统一菜单及独立文件校验
       ├─ android.itb → Android 内核 → 现有 Android 系统
       ├─ linux.itb   → Linux 内核   → 现有 Linux 根分区
       └─ UEFI 固件文件（未来）→ BootShim/专用交接 → OP8 Mu/EDK2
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

依据 `Windows-OP8/README.md`、`acpi/instantnoodle/NOTES.md` 和
`artifacts/bringup-20261012-210124/verification.json`：

- 有 instantnoodlePkg、BootShim、Mu/EDK2 构建树与 IN2010 固件来源清单。
- 修正过 HYP 与 IPC SHM 内存区域重叠，已编译 SEC 的 49 项内存描述通过静态核对。
- 记录的 RELEASE 编译、1529 项 blob 检查和 AVB NONE 验证通过；
  `hardware_tested=false`，仍缺真机 UEFI Shell／存储／USB 的有效通过记录。
- ACPI DSDT 仍从 kebab/8T 起步，部分标识占位，面板、触摸、电池等不能据此认定适配完成。
- 10 月 12 日试机包绑定的是旧 boot_a 备份，不能直接当作当前 10 月 26 日的回退包。
- 上述是本地已有记录，不是对社区支持现状的最新完整调查。

## 不能复用 Linux 交接函数的具体原因

现有 `src/xboot.c:xb_boot()` 明确检查 Linux ARM64 Image 的 text_offset、image_size、
flags、内核/ramdisk/DTB 三项及系统角色；独立文件发布器和绑定器也只接受两个已验证角色。

本地 Mu `BootShim/BootShim.S` 在启用内核头时，把 `FD_BASE` 填入 text_offset、
把 `FD_SIZE` 填入 image_size，flags 为 0。当前配置 FD 为
`0x9fc00000..0x9fefffff`（3 MiB）。这会违反现有加载器的 offset <= 2 MiB、
flags bit3 等校验；BootShim+FD 的原始长度也大于单独的 FD_SIZE。
因此不能靠把 FIT 角色改名或放宽 Android/Linux 校验来接入它。

BootShim 会把 FD 复制到固定目标地址并跳转。新增路径需分别核实：

1. SEC/BootShim 的寄存器、异常级别、MMU/cache、设备树输入和实际入口契约。
2. 在所有存储 DMA／LMB 分配前保护固件固定目标范围、原固件保留区、framebuffer、
   引导器自身及原载荷；明确复制重叠和缓存维护，继续保留 CPU P0 缓解区。
3. X-Boot 退出 UFS/USB 后，UEFI 驱动能否重新初始化；已有 Android/Linux 通过
   不能替代 UEFI 驱动重初始化验收。
4. 以有版本的 payload 类型区分 OS 内核与 firmware；角色可以叫 Windows，
   交接类型应标识 UEFI 固件，不要求伪造无意义的 ramdisk 或 Linux 头。
5. 保持原 Android/Linux 严格校验及嵌入救援；固件认证、变量存储和恢复路径单独审查。

## 推进顺序

- 先把现有两个独立 FIT 的更新、重启及固化验收完成。
- 然后更新 Windows 端口与当前设备的只读身份／内存契约；最小 RAM 候选先验证
  UEFI Shell、画面、UFS 和 USB，并保存可识别的早期启动证据。
- UEFI 自身能稳定运行后，再实现并测试 X-Boot 的通用 firmware 交接路径和第三条菜单。
- 最后准备 WinPE／Windows 存储、ACPI 和驱动验收。进入 UEFI、进入 WinPE、进入桌面、
  获得可用 GPU/网络/触摸/充电是不同里程碑，不能互相替代。

参考：[微软 SoC 平台 UEFI 要求](https://learn.microsoft.com/en-us/windows-hardware/drivers/bringup/uefi-requirements-that-apply-to-all-windows-platforms)、
[Windows ACPI 表](https://learn.microsoft.com/en-us/windows-hardware/drivers/bringup/acpi-system-description-tables)、
[UEFI 启动文件与 BCD](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/bcd-system-store-settings-for-uefi?view=windows-11)。
