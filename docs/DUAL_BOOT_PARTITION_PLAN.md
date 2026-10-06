# XeinOS + Linux 双系统分区规划

日期：2026-10-04。对象：当前主板 `<device-serial>`，OnePlus 8 / IN2010。
状态：初始设计草案；初次规划阶段没有修改 GPT、缩小 userdata 或安装 Linux 根文件系统。
恢复 XeinOS 六个已核对镜像是另一项已授权操作，不代表授权重新分区。

## 推荐结构

保留 Android 原有 A/B 槽位，在 userdata 所在 UFS LUN 上另建独立 Linux
根分区。建议先给 Linux 32 GiB，内核、包缓存、桌面和用户文件均在其中。
不单独分 `/home`，不预留交换分区；后续按实际内存和使用情况配置 zram。
共享文件区先不建，需要时再规划 8–16 GiB。

| 区域 | 规划 | 用途及约束 |
| --- | --- | --- |
| 原厂启动链、modem、persist 等 | 保持原位置、大小与内容 | 固件、基带、传感器/指纹校准等，不作空间来源 |
| boot / dtbo / recovery / vbmeta 的 A/B 分区 | 保持分区边界 | Android 启动、回滚与救援；B 槽当前是否完整可启动须另行验证 |
| super | 保持现有边界与 Android 逻辑分区结构 | system / vendor / product 等；当前备份大小 15,032,385,536 字节，即 14 GiB |
| metadata | 保持现有 16 MiB 边界 | Android 数据加密所需状态，不与 Linux 共用 |
| userdata | 当前约 219.80 GiB，保留起始位置、按最终方案减小末端 | XeinOS 应用和个人数据，继续使用 Android 加密 |
| linux_root（新增） | 建议 32 GiB，ext4 | Linux 的 `/`、`/home`、`/boot`、应用与缓存；使用独立 GPT PARTUUID |
| shared（可选，暂不创建） | 以后按需求规划 8–16 GiB | 两系统交换普通文件；文件系统和自动挂载支持须双方验证 |

这是各分区的用途示意，**不是当前 GPT 的物理排列或可执行扇区表**。UFS 有
多个 LUN，不能把上表当作单块磁盘顺序。恢复完成后从当前 bootloader 读取：
userdata 为 `0x36F3453000`（236,009,631,744 字节，约 219.80 GiB），文件系统
报告为 F2FS；metadata 为 `0x1000000`（16 MiB）；super 为 `0x380000000`
（14 GiB）。记录为 `artifacts/device-trial-20261004/partition-fastboot.json`。
若划出 32 GiB 且暂不建共享分区，userdata 理论剩约 187.80 GiB，实际值还须
扣除对齐损耗。这不是设置界面最终显示的可用容量。

随后在 XeinOS recovery 通过只读方式取得 `sda` 的主/备 GPT。两份 header
和条目数组的 CRC 均通过，条目一致。该 LUN 使用 4096 字节逻辑扇区，
userdata 是最后一个分区（`sda23`）；GPT 共 32 个条目，已使用 23 个，
所以新增独立 Linux 分区在布局层面可行。记录为
`artifacts/device-trial-20261004/partition-layout/gpt-verified.json`。

按 1 MiB 对齐，具体设计如下，**LBA 单位均为 4096 字节，末端包含在内**：

| 分区 | 起始 LBA | 结束 LBA | 容量 |
| --- | ---: | ---: | ---: |
| 原 userdata（现状） | 4,133,800 | 61,753,338 | 236,009,631,744 字节，约 219.80 GiB |
| 新 userdata（设计） | 4,133,800 | 53,364,479 | 201,648,865,280 字节，约 187.80 GiB |
| linux_root（设计，第 24 条目） | 53,364,480 | 61,753,087 | 34,359,738,368 字节，32 GiB |
| 保留对齐尾部 | 61,753,088 | 61,753,338 | 1,028,096 字节 |

旧 userdata 起始位置和 PARTUUID 保留；linux_root 的新 GUID 在实际获准
安装时生成。其它 22 个分区全部保持原边界。这个具体方案没有共享区，也
没有写入设备；机器可读差异为 `partition-layout/proposed-32gib.json`。
分区表层面的可行性不等于 Android 加密、恢复出厂及后续更新已经适配完成。

```text
原厂启动链 → X-Boot 菜单（部署位置待验证）
               ├─ XeinOS → 原 Android A/B + super + metadata + userdata
               └─ Linux  → 主线内核 + initramfs + linux_root（独立 ext4）
```

## 为什么不直接 A 槽 Linux、B 槽 Android

Android A/B 的作用是更新和回滚，槽位主要复制系统启动负载，不会自动给每槽
生成一套 userdata 和 metadata。把 B 槽改为 Linux 会占用 Android 更新目标，
后续 OTA 可能覆盖 Linux 入口。Linux 仍需要独立根文件系统。因此把“选择
Linux/XeinOS”和“Android 当前 A/B 槽”分开设计。依据为
[AOSP A/B 更新说明](https://source.android.com/docs/core/ota/ab)。

当前 X-Boot Android 入口绑定配置中的槽位，并要求与 ABL 报告的当前槽一致。
它没有实现自动读取另一槽 boot、任意切槽或完整 OTA 联动。第一阶段保持 A
槽验证，不能把现有原型描述为已支持两槽升级。

## 容量确定与迁移方法

开始重新分区前，需要在恢复镜像写入完成、设备空闲后，读取当前板的布局：

1. 确认 userdata、metadata、super 大小；取得 by-name 对应设备及 UFS LUN。
2. 获取 userdata 所在 LUN 的主/备 GPT、分区起止扇区、磁盘容量、扇区大小和
   可用 GPT 条目。确认 userdata 是否是该 LUN 最后一段可调整的数据区域。
3. 检查 Android 当前 userdata 的文件系统、加密方式及实际已用空间，检查
   Android 更新/快照状态。迁移期间不能存在尚未完成的 OTA 快照合并。
4. 按原有对齐边界计算新 userdata 末端和 linux_root 起止；优先按 1 MiB
   对齐，并保留磁盘尾部备份 GPT 的空间。保存机器可读的旧/新布局差异。

若 userdata 确实位于可调整尾部，容量公式为：

`新 userdata 容量 = 原 userdata 容量 − Linux 容量 − 可选共享容量 − 对齐损耗`

**不能把修改 GPT 末端当成完成缩容。** 文件系统和加密映射必须与新边界
一致。默认迁移路径是备份所需 Android 数据、在离线 recovery 中重新规划，
再按 XeinOS 支持的方式重新创建 userdata；不承诺 F2FS 或加密 ext4 能原地
安全缩小。metadata 是否需要重建由确认后的加密流程决定，必须另行明确授权。
如果 userdata 不在可调整尾部，暂停这套布局，不移动固件分区凑空间。

届时需要用户批准具体布局及所需的数据清除。目前只做读取与设计。

## Linux 根分区与当前代码对接

新分区应使用唯一 GPT PARTUUID，ext4 文件系统标签 `xboot-linux-root`，并包含
`/etc/xboot-root`，其内容为 `oneplus,instantnoodle`，另需可执行 `/sbin/init`。
配置中的 Linux bootargs 加入唯一参数：

```text
xboot.root=PARTUUID=<实际新建分区的 GUID>
```

现有 `initramfs/init` 会匹配 PARTUUID 和文件系统标签，先 `ro,noload` 挂载
检查机型标记，再以读写方式挂载并 `switch_root`。它不会自动使用 Android
userdata；当前配置未指定根分区，Linux 入口尚不能据此进入完整桌面系统。
安装后要同时核对实际根设备与该配置的 GUID，不能直接套用 `/dev/sdaXX`。

当前内核、DTB、initramfs 随 FIT 打包，所以这一阶段不需要新增 ESP 或独立
Linux boot 分区。未来如果改用 UEFI/GRUB，或让 X-Boot 直接从 UFS 读取内核，
再规划 ESP 和更新方式；单独新增一个叫 xboot 的 GPT 分区不会让原厂 ABL
自动找到它。

## 临时替代方案的限制

| 方案 | 判断 |
| --- | --- |
| 在 super 中新增 linux_root 逻辑分区 | 只适合另行实验：须先核实空闲 extent 和分组配额；完整 super 刷写会覆盖布局；现有 PID 1 不解析 LP 元数据、不建立 dm-linear，因此当前不能直接启动 |
| 把 Linux 镜像放在 Android `/data` | 不作为当前方案：早期 Linux 不具备 Android FBE 解密流程，不能保证开机时访问该镜像 |
| 把整块 userdata 改作 Linux | 不符合两套系统独立保留 Android 应用数据的目标 |
| 独立物理 linux_root | 推荐：后续 Linux 更新与 Android super 写入分开；实际 GPT 可行性仍待当前板布局确认 |

super 的逻辑分区不是普通 GPT 分区，Android 通过 LP 元数据和 device-mapper
映射管理，参考
[AOSP 动态分区实现](https://source.android.com/docs/core/ota/dynamic_partitions/implement)。
以上替代方案的取舍是结合本仓库实现作出的设计判断。

## 引导器固化与更新

先证明“匹配分区的 XeinOS 正常启动 → X-Boot 菜单按键正常 → 菜单交接进入
XeinOS”。再在得到具体重新分区授权后安装独立 Linux 根分区并测试 Linux。
原厂 bootloader 和可工作的 recovery 始终要保留救援路径。

现阶段继续临时启动。最终若把 X-Boot 固化到 boot 槽位，必须让 XeinOS
更新流程按新槽内核/ramdisk/DTB 重新生成对应 FIT，并与槽位元数据同步，
否则菜单可能继续使用旧内核，或被 OTA 直接覆盖。以 recovery 作为菜单入口
也要先解决 recovery 救援入口，不直接覆盖唯一已验证的救援能力。

需要实测 Android factory reset、完整 ROM 刷写、Linux 更新及回滚对新布局
的影响。尤其刷回官包或厂家救砖工具可能恢复原 GPT；独立 Linux 分区并不
意味着所有厂商刷机工具都保证保留它。

## 验证边界

已经由用户确认 X-Boot 菜单显示和电源键响应。音量键修复已通过主机测试，
尚未真机验证。恢复后正常 XeinOS 启动因 F74 数据密钥解密失败（keystore
错误 -38，随后 init_user0_failed）进入 recovery。用户随后批准用 recovery
清除当前 userdata/metadata 继续测试；这是数据重建授权，不是重新分区授权。
数据重建后原 XeinOS 静音基线已确认正常启动，boot_completed=1。
补齐 DDR 类型和屏幕参数后，Android 经菜单完整启动已确认，系统同时报告
`sys.boot_completed=1` 与 `ro.boot.xboot=1`。独立 Linux 分区安装和双系统长期
共存仍需验证。本方案为后续实施的设计依据，不是已完成的分区部署记录。

版本字段修复后，菜单交接已通过 Android 数据解密，但 NPU 空指针导致重启，
随后回退原 boot 才进入桌面；该历史失败已由 DDR 类型与屏幕参数转交修复，
后续直接启动验证记录见 `docs/XEINOS_INTEGRATION.md`。

## 用户确认的五五分配

2026-10-04 用户在重新分区并清除当前数据的明确问题下回复“对半55开”。
因此实施方案调整为 Android userdata 与独立 Arch Linux 各一半，而非上文
32 GiB 建议。1 MiB 对齐后的 userdata 为 118,003,957,760 字节（109.89975 GiB），
linux_root 为 118,004,645,888 字节（109.90039 GiB）。两者差 688,128 字节。
其它 22 项 GPT 条目逐字节保持，userdata 起点和 PARTUUID 保持；机器可读
方案与两份原/新 GPT 为 `artifacts/dualboot-half/`。脚本 `scripts/dualboot_gpt.py`
只离线生成方案，安装必须单独核对当前设备原表、离线挂载状态和写入回读。
