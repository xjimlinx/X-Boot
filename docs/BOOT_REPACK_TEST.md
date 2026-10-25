# 保留当前双系统负载，单独测试新 X-Boot

可以完整导出当前 boot 分区，再只替换容器中的 X-Boot，生成候选测试镜像。
直接把完整备份原样写回只能恢复旧状态，不会更新 X-Boot。
首次只实现和验证主机离线流程。随后用户确认只读连接和备份，已完成下文的
当前设备导出及主机打包；没有写入任何分区、切槽或重启。

## 当前镜像的结构与替换范围

历史已运行的 OP8 镜像是 Android header v2；本仓库实际打包布局如下。

| 位置 | 内容 | 本次离线替换 |
|---|---|---|
| 外层 kernel 的 gzip 内容 | `u-boot-nodtb.bin` + 内嵌 OP8 控制 DTB | 只换 `u-boot-nodtb.bin`，保留原控制树 |
| 外层 ramdisk | FIT，含 Android/Linux 的 kernel、ramdisk、FDT、参数与 Android 源槽位 | 原字节保留，校验六个 SHA-256 |
| 外层 DTB | ABL 使用的完整厂商 DTB 集合 | 原字节保留，不改已安装 DTBO |
| boot header | 地址、页大小、cmdline、系统版本/安全补丁等 | 只更新 kernel_size 和旧式 image ID |
| 原 AVB footer | 原镜像的完整性信息 | 不复制到候选；修改内容后必须重新处理 |

Android v2 字段含义参考 [AOSP boot image header](https://source.android.com/docs/core/architecture/bootloader/boot-image-header)。
具体 X-Boot/FIT 布局依据本仓库 `scripts/package.py` 和保存的镜像，不由通用
Android 文档推断。特别要保留外层 OS/补丁版本，项目历史记录中它影响 Android
数据密钥；不能为了更新菜单顺便清零这些字段。

新工具 `scripts/repack_xboot.py` 只读主机上的普通文件，要求输入 SHA-256，
拒绝已有输出目录、普通 Android ramdisk、错误机型、损坏或外置 FIT、缺失控制树、
非 OP8/已追加 DTB 的 U-Boot 二进制，以及超出分区容量的结果。
控制树位置依据固定底座 ARM64 `start.S` 的 `_end_ofs`；换启动代码布局后需要
重新审查这个解析器。当前工具仅支持本项目的厂商外层 DTB / 内嵌控制树方案，
不自动转换其他打包格式，也不扫描手机分区。

## 主机操作

有**本次手机状态对应的完整 boot 导出文件**后，使用新目录执行：

```sh
python3 scripts/repack_xboot.py \
  --image artifacts/current-backup/boot_a.img \
  --image-sha256 <完整备份的SHA256> \
  --uboot artifacts/fork-review-69hdn595/build-op8/u-boot-nodtb.bin \
  --uboot-sha256 8b1e0b0f10642f1216191f6a2353592709f875832d270a595c41b70faa5d25fd \
  --output artifacts/current-xboot-trial
```

这些输入路径是示例；实际本次备份目录见下面的只读备份记录。输出提供原镜像完整副本
`rollback.img`、提取出的旧 X-Boot/控制树/FIT/厂商 DTB、新 `xboot-test.img`、
manifest 与 SHA256SUMS。候选没有 AVB footer，manifest 明确为 `flash_ready:false`。
这表示离线替换已完成，不表示已经满足本机当前 AVB 策略或已真机启动。

现有 `prepare_persistent_boot.py` 可以生成历史配置使用的 96 MiB、algorithm NONE
容器；它依赖解锁与允许该容器的 vbmeta 策略。首次历史示例没有运行它；后续实际
备份阶段核对了当前 `vbmeta_a` 头部 flags=3，才生成单独的完整候选。
没有为测试修改 vbmeta、dtbo 或 recovery。

## 当前主机验证

例子基于历史镜像 `artifacts/op8-dualboot-lpi-rs5-persistent/boot_a.img`，
SHA-256 `d5cb244460ebfad0fe9bbc4ed46bd86c639d74993347ddab6c1c37d55a6039cc`。
新 X-Boot 来自本地衍生分支 `09c0073303fdc5ee11585ed7ee6bdb467274d8ae` 的 OP8 构建。

结果位于 `artifacts/boot-repack-review-tfc4ld3u/`，其中 `historical-demo/` 仅验证流程，
**不能代表当前手机的测试包**。已经验证两套 OS 的 FIT、控制 DTB、厂商 DTB 原字节
不变，rollback 与原始 96 MiB 文件完全相同；另用 AOSP `unpack_bootimg.py` 独立
拆包核对输出，AOSP `mkbootimg.py` 重建后整个候选镜像字节一致，SHA256SUMS 通过。
完整主机测试共 78 项通过，其中 9 项新增测试覆盖负载保留、元数据、旧 footer 去除、损坏负载、
错误机型/二进制、源文件哈希与拒绝普通 Android boot 等情况。

## 真机测试的下一步

1. 用户解除本次操作涉及的设备只读限制后，核对设备身份、当前系统及实际槽位，
   完整导出 `boot_a`、`boot_b`，记录各自容量与 SHA-256。备份必须是本次状态，
   不能用 10 月初的旧备份代替。可使用系统已有的、允许 shell 调用的 AOSP `su`
   只读入口；没有可用权限时先报告，不自动重启 adbd、改变权限、安装提权工具、
   更换 recovery 或重启。也不假定厂商 fastboot 支持读取分区。
2. 基于实际使用槽位的导出，离线生成新候选，核对 OS 参数/负载、控制树、版本及
   回退镜像，并单独核对当前解锁与 AVB 策略。
3. 可优先考虑本机历史成功过的临时 `fastboot boot` 路径；临时启动本身需要设备
   重启/模式切换权限，也会执行真实系统，不能把它描述成静态检查。
4. 若用户选择固化测试，再针对具体候选和具体槽位执行经授权的写入；不自动刷
   两槽、切槽、写 misc 或扩大到其他分区。Android FIT 有源槽位限制，不能把
   “复制到 boot_b”视为无需检查的备份策略。回滚恢复该槽的本次完整原始镜像。

旧 `install_boot_entry.py` 不适用于本轮无设备接触的计划验证：模块顶层的序列号
解析可能执行 `fastboot devices`，并且它的回退镜像/布局检查绑定历史资料。
历史示例阶段只读过源代码，没有运行该工具或任何设备命令；后续用户授权的
设备只读备份见下一节，旧安装工具始终未执行。

## 用户确认后的当前只读备份与候选（2026-10-12）

在上述历史验证之后，用户确认“只读连接 OP8，核对当前槽位并导出 boot_a/boot_b”。
设备确认是 instantnoodle / IN2010，Android 17 userdebug，槽 `_a`，状态 `orange`，
`sys.boot_completed=1`、`ro.boot.xboot=1`。没有重新启动设备或 adbd。
初始 shell uid=2000，通过系统已安装的 AOSP `su 0` 执行只读命令，将分区直接
流式输出到主机，不在手机上写临时文件，也没有运行任何 fastboot 命令。

目录为 `artifacts/current-boot-backup-20261012-0yplu760/`。
两槽均是 100663296 字节，各槽导出前远端 SHA-256、主机 SHA-256、导出后远端
SHA-256 三者一致。设备身份/槽位/选定启动属性在备份前后保持一致。

| 备份 | SHA-256 |
|---|---|
| `boot_a.img` | `18a582ab2a84865a4a3fc158095d118ca2ff6b8a80732d4baff5a2f5c9717bf1` |
| `boot_b.img` | `d5cb244460ebfad0fe9bbc4ed46bd86c639d74993347ddab6c1c37d55a6039cc` |

B 槽与历史 rs5 镜像一致，A 槽与它不同。两槽不能互当完整回退镜像；实际候选
只以当前 A 槽备份为基底，保留 A 槽 FIT 原字节及其中 Android 源槽位 `a`。

另外只读了 `vbmeta_a` 前 256 字节以解析当前头部，flags=3；不是完整 vbmeta 备份，
也没有执行其完整签名验证。当前 boot_a 的 footer 信息为 algorithm NONE。
这些是本次读到的资料，不能替代未来写入时重新核对 bootloader 解锁和槽位状态。

| 候选 | 路径（相对备份目录） | SHA-256 |
|---|---|---|
| 临时启动容器，无 AVB footer | `current-xboot-trial/xboot-test.img` | `0d57118a2c617021da103d8fcde4bde5418577bbdf130044c98ad4fbdb80f181` |
| 96 MiB、带新 AVB footer | `current-xboot-persistent/boot_a.img` | `a3daabd4c453bdbd76ae56c3d2b2ba5dd2eef47de4d3fbe82b1111c931e231d0` |

AOSP mkbootimg 重建字节一致、unpack_bootimg 负载一致、SHA256SUMS 和完整候选的
AVB footer 验证通过。两套 OS/FIT、控制树、厂商 DTB、版本/补丁及其他 header
字段保持不变，只更新 X-Boot 二进制及由此产生的大小、image ID、AVB 完整性信息。
证据见该目录 `manifest.json`、`test-package-validation.json` 与打包/解包日志。

本次授权止于只读备份与主机准备：没有临时启动或固化，未验证新版 X-Boot 的
真机菜单、fastboot/recovery 跳转或系统交接，也没有运行 QEMU。下一步设备运行
或写入需要用户针对候选及具体动作确认。
