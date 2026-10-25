# 独立 Android／Linux 启动镜像

2026-10-26 当前方案：不改 GPT，复用现有未加密的 `linux_root` 文件系统。
选择器已安装到 `boot_a`，Android/Linux 均通过独立文件的正常开机验收；后续加入并验证
[持久化设置](PERSISTENT_SETTINGS.md)。下面保留各阶段的测试证据和格式契约。
默认构建不启用独立存储功能，使用 `--storage` 显式打开。

```text
ABL → X-Boot 选择器（暂留内嵌的两个系统作为救援）
       ├─ Android → linux_root:/boot/xboot-store/android.itb
       └─ Linux   → linux_root:/boot/xboot-store/linux.itb
```

两个文件各自包含内核、ramdisk、设备树及 SHA-256；更新其中一个不必重新打包另一个。
Android 的 system/vendor/源槽，以及 Linux 的根文件系统和匹配模块仍各自独立存在，
没有塞进这两个 FIT，也没有因此取消版本兼容要求。

## 通用读取接口与平台边界

选择器 FIT 的 `/xboot-stores/{android,linux}` 有两种显式绑定：

- 文件：`partuuid`、`partition-label`、`path` 三项一起指定。两个系统可共享同一
  GPT UUID 和标签，但必须指向不同的规范绝对路径，禁止 `..`、重复斜杠等。
- 原始 FIT：只有 `partuuid`，要求 GPT 标签为 `xboot_android`／`xboot_linux`，
  完整的内嵌 FIT 从分区字节 0 开始。这是保留的实验接口，本次手机未创建此类分区。

复用固定上游 U-Boot 的 GPT、block、filesystem 和 libfdt API；不固定 `sdaNN`，
UUID 必须唯一，标签也必须匹配。手机只探测 UFS 下的 SCSI，QEMU 使用 VirtIO。
尚未实现完整 bootstd bootmeth；文件格式及读盘层可复用，Android 的 ABL 状态、源槽、
内存与固件契约仍由现有平台验证路径处理。

镜像上限 96 MiB，分配有边界、DMA 对齐的 LMB 内存。文件读取要求实际长度与文件大小
一致、完整 FDT 且无尾随数据；原始读取另检查磁盘和分区边界、两次头部一致。
两种路径都拒绝外置 FIT 数据，校验机型、唯一 OS 配置、ARM64 元数据、设备树和每项
镜像 SHA-256。Android 槽位必须匹配回退包，并核对 ABL 的 orange 状态及实际槽位。
读盘前保留已接受设备树的内存区域，包括 Android CPU P0 的映射 4 KiB 缓解区。

## 存储生命周期与救援

固定上游 Qualcomm UFS 驱动没有 remove 回调；`scripts/storage_patch.py` 按精确版本
锚点补充可选退出路径：关闭中断和队列，清除 HCE，有限等待并回读确认，成功后才退出
PHY、释放时钟和描述符；重探测平衡 PHY 引用并清理旧子设备绑定。

探测或退出失败会锁定不安全状态，禁止内核交接；可能仍被 DMA 使用的缓冲区不会释放。
普通加载／校验失败只有在控制器确认停止后才允许内嵌回退。内核交接后返回不再尝试另一个
内核。原有软件 `xboot fastboot` 仍未修好，不能把 USB 消失当成复位成功；硬件按键进入
原厂 fastboot 已实测，安装分区备份保留。

- `xboot check`：检查内嵌启动包。
- `xboot store-check android|linux`：严格检查指定的独立镜像，不能用回退成功冒充通过。
- `xboot boot android|linux`：优先独立文件，允许安全的同系统内嵌回退。
- `xboot boot-embedded android|linux`：明确绕过独立存储，使用内嵌救援；仍受硬件安全状态限制。

## 可复现的导出与更新

`scripts/split_fit.py` 从带输入 SHA-256 的原双系统 FIT 导出 `android.itb`、`linux.itb`，
保留各自配置和全部镜像／哈希属性，移除另一个系统和选择器存储绑定。
`scripts/bind_stores.py` 为选择器添加上述绑定，并验证内嵌回退内容不变。
两者只有主机文件操作，不接触手机或 GPT。

`scripts/repack_xboot.py` 可用 `--selector-fit` 和对应 SHA-256 将绑定后的 FIT 放回
保留原机 header 的候选 boot.img。它对比完整的根属性及回退子树，只允许存储绑定不同；
内核、ramdisk、DTB、配置或其他回退属性变化都会拒绝。随后才可用
`scripts/prepare_persistent_boot.py` 离线添加与当前解锁设备策略匹配的 AVB footer。
打包、校验和安装是独立步骤，脚本不会自行刷写。

```sh
python3 scripts/split_fit.py --fit ORIGINAL.itb --fit-sha256 SHA256 --out artifacts/exports-NEW
python3 scripts/bind_stores.py --fit ORIGINAL.itb --fit-sha256 SHA256 \
  --android-partuuid UUID --android-partition-label linux_root \
  --android-path /boot/xboot-store/android.itb \
  --linux-partuuid UUID --linux-partition-label linux_root \
  --linux-path /boot/xboot-store/linux.itb --out artifacts/bindings-NEW
python3 scripts/build_fit_store_put.py --out artifacts/publisher-NEW
python3 scripts/repack_xboot.py --image ORIGINAL_BOOT.img --image-sha256 BOOT_SHA \
  --uboot build/storage-device-op8-files/u-boot-nodtb.bin --uboot-sha256 UBOOT_SHA \
  --selector-fit artifacts/bindings-NEW/selector.itb --selector-fit-sha256 FIT_SHA \
  --output artifacts/repacked-NEW
```

`tools/fit_store_put.c` 的原子发布器只更新私有目录内所选角色：

```text
fit-store-put DIRECTORY ROLE TARGET NEW_SHA256 OLD_SHA256_OR_- INPUT
```

`-` 只允许首次创建，后续必须给出当前文件的预期哈希。发布器使用独立角色锁、
目录 FD、禁止符号链接、有限长度、完整新文件哈希和 FIT 机型／单一角色检查；完整的
载荷语义及每项哈希仍由导出工具与引导器校验。先写临时文件并 fsync，再保留当前文件
为 `ROLE.previous.itb` 并同步目录，最后原子 rename 发布新文件并同步目录。
它没有挂载、分区或引导器写入 API，另一角色不参与更新。退出码 3 表示 rename 已发生
但持久化确认失败，需要检查 current/previous；不能假定失败就毫无修改。

主机 ASAN/UBSAN 测试覆盖两角色独立更新、旧版本保存、错误哈希／机型／角色、过期更新、
符号链接/FIFO、并发写入，以及三个关键阶段杀死写进程。该测试证明进程异常退出行为，
不能替代真实断电及存储介质持久化测试。发布器不自动删除残留 `.next` 文件，也没有
自动开机成功计数／跨代回滚策略。模块匹配、Android 源槽及 OTA 保留选择器仍需维护。

## 验证命令

```sh
python3 scripts/build.py qemu --jobs 32 --storage --output build/storage-qemu
python3 scripts/build.py op8 --jobs 32 --storage --output build/storage-device-op8-files
python3 -m unittest discover -s tests -v
python3 scripts/qemu_storage_smoke.py --out artifacts/storage-qemu-NEW
python3 scripts/static_check.py --target op8 --build build/storage-device-op8-files \
  --sources xboot xboot_storage --output artifacts/storage-analyzer-NEW
```

独立 FIT 阶段主机测试 90 项、QEMU 存储场景 24 项（含文件、原始读取及强制内嵌救援）；
OP8 实际编译参数下两份源文件通过 GCC `-fanalyzer` 和警告转错误检查。
QEMU 交接使用测试载荷，不能当作真实 OS 或 OP8 UFS 验收。

## 授权实机进展

1. 两次早期软件 fastboot 试验失败，由用户硬件按键恢复；未修改安装分区。
2. 跳过软件复位后，RAM 选择器成功交接 Android，专用参数排除了异常重启回旧包。
3. UFS/GPT 实机负对照正确拒绝标签不匹配，退出控制器后成功交接 Android。
4. 现有 `linux_root` 原先有历史 ext4 错误。用户单独授权后，先保存元数据镜像、
   实际将覆盖的块和 undo，在主机使用同版工具演练，再做保守修复；只读复查通过。
   这是现有文件系统修复，不是格式化或分区迁移，元数据备份不等于全文件备份。
5. 新建 `/boot/xboot-store`，通过发布器写入两个独立 FIT，回读哈希一致。
6. RAM 选择器真实读取两文件，严格校验和控制器停止均成功；Android 从独立文件
   完成开机，读到 `androidboot.xboot_trial=files_android_v5`，boot_a 原哈希未变。
7. 同一候选选择 Linux 后，SSH 实测内核 `7.2.5-op8-mainline`，根为正确的 linux_root，
   `systemctl is-system-running` 返回 running，读到 `xboot.trial=files_linux_v5`。
   两个独立 FIT 的设备端哈希与发布结果一致，确认两套真实系统均从独立文件开机。

原始证据在忽略目录 `artifacts/storage-device-review-20261025-v2/` 及相邻适配仓库
`outputs/xboot-files-*`、`outputs/xboot-linux-metadata-*`，不提交设备日志或二进制。
设备端顺序更新 Android、Linux 两文件后，每次均核对另一角色哈希不变及 previous
哈希等于旧版。更新内容仅为启动测试标记，三项 OS 载荷保持原字节；更新后的重启及
选择器固化结果已在后面的安装验收记录中补齐。
最终可复现打包的选择器也已从默认菜单启动更新后的 Android，读到
`androidboot.xboot_trial=files_android_v6`；七项受保护安装分区哈希未变，
八核 timer 均前进，CPU 记录器 armed=1/frozen=0/suspect=0。
主机 ACM 当轮遇到短暂 EACCES 未取得控制台，实际启动依据为系统内专用标记，
不冒称这一轮执行过主机严格检查命令。此前的双文件严格检查有独立完整日志。
更新后的 Linux 已重新开机，读到 `xboot.trial=files_linux_v6`、状态 running，
另一角色及两个 previous 的哈希仍正确，已安装 boot_a 哈希不变。CPU P0、休眠稳定性、
软件 fastboot 仍开放；本功能验收不等于整机日常稳定。

参考：[FIT](https://docs.u-boot.org/en/latest/usage/fit/howto.html)、
[分区 API](https://docs.u-boot.org/en/latest/api/part.html)、
[驱动生命周期](https://docs.u-boot.org/en/latest/develop/driver-model/design.html)。

第三系统 Windows 的 UEFI 交接缺口见 [接入方案](WINDOWS_CHAINLOAD_PLAN.md)。

便携发布器、固定来源清单和本地更新说明已保存在手机私有 `/boot/xboot-store` 内，
该安装核对了两个系统文件哈希不变。用户随后明确授权仅安装／必要回退 boot_a。候选已写入 boot_a，完整读回
哈希与准备值一致；正常 fastboot reboot 后 Android 开机，独立文件标记符合预期，
其余受保护分区哈希未变。安装后的 Linux 也通过正常菜单严格检查两个文件并启动，SSH 验证状态 running、
`xboot.trial=files_linux_v6` 和 boot_a 原候选哈希。双系统的固化验收完成。

本机 Android 的受控重启必须使用 `adb reboot normal`。空的 `adb reboot` 会产生
`reboot,shell`，没有 normal 映射，会保留故障恢复预置标记并进入 recovery。
本轮已按精确 boot UUID 关联持久 console，确认一次该路径；不能误报为 Linux
启动失败或新的 CPU 锁死。所有八核在有序退出的 NMI 检查中响应。
