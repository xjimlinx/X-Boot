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

## 后续文件访问实机通过，执行候选待读屏

相邻 Windows-OP8 0ee8626/417f6fe 的标准19模块 RAM disk/FAT 诊断随后通过，
用户确认 RAMDISK FAT RESULT=PASS status=Success。它用 EFI 文件接口读取 EFI、
BCD、SDI、WIM 四文件的首尾、检查定位和 EOF，完成关闭／断开／注销及输入全量
CRC 不变检查；各文件首尾 CRC 本轮未抄录，不声称文件接口全量 WIM 校验。
RAM boot SHA-256：`0d41f1451e151bc97668b035b283acd5160051cd6d2fcf939e15e30d250a9adc`；
私有证据在 ramdisk-trial-v1/，源代码和边界在 Windows-OP8/docs/RAMDISK-FAT-PROBE-20261027.md。

Windows-OP8 4c3d486 再组合输入映射与独立高位内存，显式尝试标准 LoadImage/StartImage
进入固定上游 ARM64 wimboot。候选已 fastboot boot 发送并完成相同 UFS 读取／关闭／
USB退出阶段，**屏幕结果待确认**；不声称 wimboot、微软引导器或手机 WinPE 已通过。
该 RAM boot SHA-256：`9ebe90183a9bf8636fbbcf2b36f551aefe39022783948d4858474166fb9e44b9`。
子镜像若返回会保留其 RAM 文件系统／回调对象并停住，避免提前清理仍存活的引用。
下一轮仍需实际屏幕证据，不能把 X-Boot 已交接当作 EFI 执行成功。

2026-10-27随后照片确认：组合高位1GiB发布、256MiB图案读回/释放及672MiB输入CRC
均通过，文件首尾CRC匹配主机参考。实际停在 WIMBOOT LoadImage=Access Denied，
尚未执行外部EFI。Windows-OP8 db47183 根据固定上游源码定位为在 DXE 驱动入口
过早加载非FV镜像，被 EndOfDxe 前的第三方镜像策略拒绝；不是存储或载荷损坏。
修正版注册真实诊断 BDS 入口，等上游 DXE dispatcher 返回后才按 PI 顺序发出
EndOfDxe/ReadyToLock，LoadImage前再发 ReadyToBoot。Security2保持原样。
主机实际上游策略重放及6项BDS生命周期、9项执行入口检查通过；修正版19模块
构建／审计通过，RAM候选 2a154d7692d283ba0373d2fc41c10bfc27fabc7a24ce2ae25bd5b8d3a9bc3b08
已临时发送，屏幕结果待确认。证据在 wimboot-bds-trial-v1/，不视为WinPE验收。

后续实机已确认 BDS 修正让 ARM64 wimboot 执行，微软引导器的未就绪服务错误继而
通过上游 RAM 变量／计数／计时基准／软件看门狗候选推进到 BlInitializeLibrary
C0000225/EFI_NOT_FOUND。最小本机 ACPI24模块候选再出现 Windows 标志和进度条，
最后 Synchronous Exception at99a27818（用户文字，只有一行，无寄存器）。
手机WinPE仍未通过。详见相邻 Windows-OP8/docs/RAM-SERVICES-20261027.md 及
MINIMAL-ACPI-20261027.md；实际 loader 源码仍为3455b13。
最新RAM候选1f6d87202a5b15f250ef56a001c8d5984cdc71ead903d5ff930a80f283c5f1c3，
私有证据minimal-acpi-trial-v2/。用户现要求USB导出日志；UEFI设备端传输尚未适配，
不能将已停止的X-Boot USB当作仍可用，也不能保留未停止的控制器DMA跨交接。
