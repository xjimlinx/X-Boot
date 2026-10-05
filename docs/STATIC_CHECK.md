# X-Boot 静态审查 — 2026-10-02

本页保留当时的审查与验证范围；修复后的代码已于 2026-10-04 重新运行 QEMU
并打包，见 [试运行记录](TRIAL_20261004.md)。下述两个未解决事项仍然存在。

范围为本仓库的 C 引导命令、配置、打包/构建脚本和独立早期 init。
MainlineLinux-OP8 与 AOSP-OP8 已由用户确认能运行，保持只读；没有修改它们的
源码、配置或产物。没有调用设备工具、访问 OP8、改变槽位或刷写。

已修复的明确问题：

| 优先级 | 问题与影响 | 修复 |
| --- | --- | --- |
| P1 | FIT 的唯一子节点可以命名为 `digest` 并携带任意 SHA-256 value。原检查把它计为哈希，而 U-Boot 只校验 `hash` 前缀节点，导致校验绕过 | 原生 `xb_part()` 强制节点名满足上游哈希识别规则，再调用实际校验器；主机测试直接编译原函数并监测校验器调用 |
| P1 | 固定版 U-Boot 的 `gzip_parse_header()` 对短头、EXTRA 长度及未终止 NAME/COMMENT 没有先检查边界 | X-Boot 调用 gunzip 前检查魔数、方法、flags、所有可选字段和 trailer 边界；ASan/UBSan 测试 131,072 组长度/flags/随机数据组合 |
| P1 | ARM64 header 的 flags bit 3 为零时，`booti` 会先搬移到 RAM 起点，再做 LMB 申请，可能覆盖固件或 FIT | 打包与原生交接同时拒绝这类内核；现有 Linux/Android 输入均为 flags=10，无需修改内核 |
| P2 | OP8 的默认配置仍有 `fatwrite`、MMC/SCSI/USB 块写入，以及 EEPROM/I2C 写命令 | 禁用相关命令和 FAT/ext4 写功能；构建完成后检查最终配置，阻止这些开关重新出现。驱动和任意代码执行能力仍存在，这不等于硬件写保护 |
| P2 | Android 参数接近 4096 字节时，最后的 mode/slot 追加可能被静默截断 | 使用含空格和 NUL 边界的完整追加；放不下则拒绝启动，测试覆盖恰好填满、溢出及 size_t 极值 |
| P2 | 在检查 LMB 保留区前读取候选 FIT；任意 NOOVERWRITE 区域也曾被当作合法 FIT 来源 | 读取前先检查重叠，只接受 ABL 明确提供的 initrd 或 X-Boot 自己固定的源区域 |
| P2 | cpio 的 `././init`、`.//init` 等别名可绕过重复检查；硬链接 init 也未拒绝 | 规范化路径后检查重复并定位 init，拒绝硬链接 init，防止替换后又被原始条目覆盖 |
| P2 | 控制 DT 的空/短 `memory/reg` 能通过零大小检查 | 校验 address/size cells 和完整的非零地址、零大小模板，不固化 RAM 容量 |
| P2 | 固定 U-Boot 提交不代表工作树干净，非受管源码改动也会参与编译 | 构建前拒绝生成路径之外的修改/新增文件；不自动覆盖这些改动 |
| P2 | 早期 init 忽略基础挂载失败，允许重复/畸形 PARTUUID，且解析 cmdline 时存在 shell glob 展开 | 挂载失败即停止，关闭参数解析时的 glob，限定唯一且完整的 UUID，blkid 禁用缓存 |

仍需处理或验证：

1. **P2，交接失败后的状态恢复。** `booti` 可能另行分配/搬移 initrd 与 FDT；
   当前失败清理只追踪 X-Boot 的三块初始缓冲区。保留区、working FDT 及上游
   分配不构成完整事务，多次失败重试可能留下状态或消耗内存。
2. **P2，设备树保留区处理。** 当前依赖上游 `boot_fdt_add_mem_rsv_regions()`；
   它返回 void、忽略部分保留失败，且每个 reserved-memory 节点只读取第一个
   reg 范围。需要逐范围核对和失败处理，才能证明任意支持的 OS DT 都被完整尊重。
3. 仅做静态修复与主机验证，未证明新版本在 QEMU 或 OP8 上完成交接。签名/AVB、
   Android 用户空间、多系统存储共存等原有适配边界仍见设计与验证文档。

本次验证：

- OP8 与 QEMU 两种 ARM64 配置重新编译通过；只编译，没有启动模拟器。
- 两种配置下 GCC 16.1.0 `-fanalyzer`、额外边界告警及 `-Werror` 通过，无诊断。
- 主机回归 **19 项通过**，其中 C 边界与 FIT 节点策略测试启用 ASan/UBSan。
  FIT 主机用例使用校验器替身测试拒绝入口，不宣称重测了上游 SHA-256 实现。
- Python 编译检查、shell 语法检查通过；早期 init 的非 PID 1 保护通过。
- 固定的兄弟目录输入全部保持原 SHA-256，原有 Linux/Android ARM64 header
  与新的限制兼容；只在内存中核对 X-Boot 的新 initramfs 和控制 DT。

日志、分析命令和本次源文件/二进制指纹位于 `artifacts/static-review/`。
原 `artifacts/op8/xboot-op8-experimental.img` 保持上一版，不包含本次修复；
`build/op8/u-boot-nodtb.bin` 已重新编译，后续 `make bundle` 才会生成新容器。
旧 QEMU 结果仅对应此前版本，保留在原位置，未用新分析结果替代。

离线复现：

```sh
make op8 qemu
make static-check
python3 scripts/static_check.py --target qemu
```

`make static-check` 依赖已有 OP8 构建配置，只做主机测试、语法与 C 静态分析。
