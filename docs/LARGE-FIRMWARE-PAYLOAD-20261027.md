# 独立大文件 → firmware 交接

## 当前实机结果

已在 OP8 RAM 候选中从既有 linux_root 读取完整 704643072 字节（672 MiB）
WinPE FAT 文件，SHA-256 校验通过，UFS controller stop result=0，随后退出 USB
并进入标准 booti 交接。用户随后确认 UEFI 屏幕显示 **HANDOFF PAYLOAD=PASS**，实际与预期 CRC 均为
**EF37D8C2**。至此完整大载荷读回已在实机通过；手机 WinPE 尚未启动。

```text
X-Boot firmware: external payload SHA-256 verified
X-Boot storage: controller stop result=0
X-Boot firmware: Image=d5a80000 payload=d6000000+2a000000 FDT=d59bc000
X-Boot USB stage 2: detach stdout; retain screen console
```

试验前 Linux 已同步并通过 systemctl --reboot-argument=bootloader reboot 正常
返回 fastboot。只读审计 boot_a、boot_b、recovery_a/b、xbl_a、xbl_config_a、abl_a
的哈希均与预期相同；安装的 selector 仍为 b65eec23...。本轮没有刷写。

RAM 候选 SHA-256：
`2a299ce41d6c0dcde5ed733d8ba12ea2321d56ce3406e9d9477cbb4485ac35ad`。
firmware Image：`cf9ca8fef3b0ea0e5e0b4653172357c1595359e1c437abbc4f33dc066870d950`。
载荷 SHA-256：`dcb67cebfb8e7bee88729d9bf8373e4e388fd085012f99d7229034243beda50e`，
主机独立 CRC32=`EF37D8C2`。私有 manifest/控制台在
`artifacts/firmware-handoff-20261027-v1/large-trial-v1/`，不提交二进制或日志。

## 实现和复现

原 OS FIT 的 96 MiB 限制不变。显式 firmware profile 可使用 fat32-v1 的
payload-store 子节点，绑定 GPT PARTUUID、label、ext4 UUID、私有绝对路径、
精确大小和 SHA-256。载荷限制为 768 MiB，LMB 只分配 3..4 GiB 中真实可用的
映射范围；不会将整份载荷再复制一次。固件工作区、P0 页面和原保留区先行保护。

文件关闭后必须停止控制器；关闭失败则阻止交接并保留可能仍被 DMA 使用的缓冲区。
固件执行前用带 watchdog 的 CRC 记录输入元数据。UEFI 专用 large-payload
构建再次检查 RAM、FDT、保留区及输入所有权，只映射载荷，不将它发布给分配器。
普通 4 MiB 小载荷 profile、Android/Linux 校验及选择状态保持独立。

```sh
python3 scripts/build.py op8 --jobs 32 --storage --firmware-autostart --output build/firmware-storage-op8-v1
python3 scripts/prepare_firmware_trial.py --help
python3 scripts/qemu_firmware_store_smoke.py --build build/qemu --output artifacts/your-new-storage-test
```

打包需显式 --payload-store JSON；对应 Windows-OP8 firmware 必须显式以
--xboot-handoff --large-payload 构建、审计、封装。二者不匹配则拒绝。发布过程见
[私有启动载荷发布](BOOT-ASSET-PUBLICATION-20261027.md)。

主机验证：实际 ext4 读取 128 MiB FAT（超过原 OS 上限）、关闭存储、ARM64 合成
固件读回 CRC；错误 FS UUID、大小、哈希均拒绝，共4项 QEMU 用例通过。
小载荷4项、原 OS10项回归通过；OP8 xboot/xboot_storage 的 GCC analyzer 通过。
Windows 实际 SEC 大载荷7项拒绝／所有权用例及实际 AddHob 内存图检查通过。
QEMU 合成固件不代表 OP8 UEFI 或 Windows 启动。

仍需标准 RAM disk/FAT、可供 Windows 使用的内存发布、ACPI/SMBIOS/运行时服务，
再验证手机 WinPE。P0 0xa1e00000 根因保持开放；本轮不是日常稳定性验收。
