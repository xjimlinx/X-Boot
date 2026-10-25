# 记住上次选择与持久化设置

2026-10-26：独立 Android/Linux 启动完成验收后，新增持久化设置。编译时用
`scripts/build.py op8 --state --jobs 32 --output build/state-op8`，该选项同时启用
独立存储读取。默认构建继续保持关闭；未绑定状态文件时保留原有 RAM 设置行为。

## 使用

启动菜单的 **Settings** 可以更改默认系统、是否记住选择、倒计时、Quiet 和图形菜单。
有有效可写状态文件时显示 **SAVED ACROSS REBOOTS**；保存失败会显示
**CHANGES NOT SAVED**，当前会话仍可使用有效设置。Reset 恢复原默认值并保存。

默认系统可选 Android、Linux 或 last。选择 last 并打开 Remember 后，下一次启动
使用上次已验证的选择；记录点在载荷校验之后、内核交接之前，不代表 OS 已成功开机。
这不是开机成功计数或故障自动回滚机制。坏记录会退回另一份有效记录，双份均无效时
使用编译默认值和手动菜单。

Linux 中也可修改，工具只原位更新自己的状态文件，不替换 inode：

```sh
sudo /boot/xboot-store/xboot-config show /boot/xboot-store
sudo /boot/xboot-store/xboot-config set /boot/xboot-store default last
sudo /boot/xboot-store/xboot-config set /boot/xboot-store remember yes
sudo /boot/xboot-store/xboot-config set /boot/xboot-store timeout 5
```

default 支持 android/linux/last，last 支持 android/linux，remember/quiet/graphics
支持 yes/no，timeout 支持 -1（禁用倒计时）至 3600。使用工具或菜单修改，避免用编辑器
替换二进制状态文件。双份记录损坏后，可在原 inode 上恢复保留的状态文件内容；
重建文件会改变身份或 inode，需审查并更新选择器绑定。

`xboot state` 查看持久状态，`xboot state-save` 保存当前白名单环境值。
`xboot boot-embedded android|linux` 绕过状态读取和保存，使用内嵌救援；已经发生的
控制器不安全状态仍禁止内核交接，需要硬件 fastboot 恢复。

## 存储契约

状态是 Linux 分区私有 `/boot/xboot-store/xboot.state` 文件，初次用原生 Linux ext4
驱动创建并同步。选择器的 `/xboot-settings` 绑定 GPT PARTUUID、标签、规范文件路径、
inode 和随机文件 ID。8 KiB 文件由两个 4 KiB 记录组成，含版本、序号、固定槽位、CRC32
和有限设置值，保持一份有效旧记录；序号不能绕回。

U-Boot 只读取 ext4 元数据，并严格限制为 root:root、0600、单链接、已完整分配且
初始化的 8 KiB 文件，以及简单的零层 extent。每次保存重新发现并核对映射，只写
归属已确认的非活动数据块，检查 SCSI WRITE10 与无数据 SYNCHRONIZE CACHE 结果，
读回新记录并确认另一记录不变，然后退出 UFS。文件系统不干净时禁止此写入。
不更新 inode、目录、位图或日志，不提供通用分区写入命令。

与 GRUB 的预分配 environment block 原理相近，本格式为本项目的双记录格式，
不能用 grub-editenv 编辑。参考 [GNU GRUB environment block](https://www.gnu.org/software/grub/manual/grub/html_node/Environment-block.html)。

没有直接启用通用 ext4 写入：现有 U-Boot 对 metadata_csum/metadata_csum_seed 等
特性只提供部分只读支持。隔离 QEMU 对照试验中，开启 CONFIG_EXT4_WRITE 后，旧格式
写入/fsck 通过；与手机相同特性的格式仍拒绝写入且内容未变。Linux 系统本身已可读写，
不需要为这项设置转换整个根文件系统。

## 构建、初始化与绑定

`tools/xboot-config.c` 可用宿主编译器构建测试工具，也可用静态 ARM64 工具链构建：

```sh
aarch64-linux-gnu-gcc -std=c11 -O2 -Wall -Wextra -Werror -static -no-pie \
  -I src tools/xboot-config.c -o xboot-config
python3 -m unittest discover -s tests -v
python3 scripts/build.py qemu --state --jobs 32 --output build/state-qemu
python3 scripts/qemu_state_smoke.py --out artifacts/state-qemu-NEW
```

`create DIRECTORY` 只新建 xboot.state，拒绝覆盖；目录和文件必须由调用者拥有且
不能被组/其他用户写入，符号链接、硬链接、FIFO 和错误长度会拒绝。
创建后在目标文件系统上保存 create/show 的 JSON，再绑定文件身份；宿主复制文件的
inode 不能冒充目标文件系统的 inode。

```sh
python3 scripts/bind_settings.py --fit selector.itb --fit-sha256 SHA256 \
  --state-metadata state-metadata.json --partuuid UUID \
  --partition-label linux_root --path /boot/xboot-store/xboot.state \
  --out artifacts/settings-binding-NEW
```

绑定工具只操作主机文件，确认全部 OS 属性和载荷保持原样。接着用
`scripts/repack_xboot.py --selector-fit ...` 准备 RAM 候选；持久 boot 包仍需独立
添加 AVB footer、验证和按范围安装，不会自动刷写任何分区。

## 验证与实际边界

- 97 项主机回归通过，其中状态测试执行真实 C 核心和原生配置工具，含 ASAN/UBSAN、
  所有非活动记录写入前缀、CRC 与所有权错误、身份/inode 绑定、并发和序号溢出。
- 13 项 ARM64 QEMU 状态场景通过：配置跨重启、分别记住 Android/Linux、自动倒计时、
  内嵌救援、损坏和不匹配回退。现代 ext4 整盘比对确认只修改两个状态数据块，
  正常保存后 fsck 通过。QEMU 使用 directsync 测试盘，不证明 OP8 的刷新实现。
- OP8、QEMU --state 编译通过；OP8 的 xboot/storage/state/settings 经实际编译参数
  GCC -fanalyzer 与警告转错误检查通过。
- 实机 RAM 候选读取状态后 Android 开机；保存倒计时 3→5，再选择 Linux，保存和
  SCSI 刷新成功，进入 Linux 后原生工具读回正确，独立 OS 文件哈希不变。
- 用户请求部署后，仅 boot_a 更新为记忆版；安装后读回哈希一致，未发送选择命令，
  真实倒计时 5 秒后自动启动记住的 Linux，SSH 验证状态 running 和第 4 代记录。
- 安装版随后选择 Android，保存第 5 代记录；再次明确正常重启，在未发送选择命令的
  情况下倒计时自动进入 Android。原生工具回读 last=android、timeout=5，状态文件
  哈希保持不变。Linux 根分区未挂载时只读 e2fsck 返回 0；其余受保护分区哈希未变，
  Android 八核 timer 前进且锁死记录器 armed=1/frozen=0/suspect=0。

设置文件由引导器原位修改内容，文件 mtime 不代表最后保存时间，以记录 generation 为准。

Android 的编译默认命令行与启动器参数合并后可能达到内核长度上限。诊断的
xboot.settings_support/settings_generation 可从 `/sys/firmware/devicetree/base/chosen/bootargs`
核对，不能只凭 `/proc/cmdline` 尾部缺少标记认定候选未运行。

以上不是实际断电破坏试验或整机日常稳定认证；CPU P0 和 Linux 空闲黑屏仍单独开放。
原始证据在忽略的 artifacts/state-* 与适配仓库 outputs/xboot-state-*，不提交日志或二进制。
