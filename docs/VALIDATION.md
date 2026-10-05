# X-Boot 0.1 离线验证 — 2026-10-02

2026-10-04 的修复后构建、QEMU 重测与 F74 容器见
[新的试运行记录](TRIAL_20261004.md)。此页内容为历史记录，原产物已备份到
`artifacts/trial-20261004/previous/`；默认产物路径现在对应新版本。

此页保留静态审查修复之前的构建、模拟器与镜像验证记录。后续源代码修复及
19 项主机回归见 [静态审查](STATIC_CHECK.md)；本次没有重新运行 QEMU，也没有
重新生成此页所述的实验容器，不能把旧模拟器结果视为新代码的运行验证。

OP8/SM8250 的 ARM64 二级引导程序与实验启动包已经生成。
没有连接、读取或写入手机；也没有部署两个完整 OS 或验证 OP8 上的冷启动。

| 检查 | 结果 | 证据/范围 |
| --- | --- | --- |
| 固定 U-Boot v2026.01 + OP8 配置编译 | 通过 | `artifacts/build-op8.log`，包含 `CONFIG_CMD_XBOOT=y`，关闭 QEMU 专用开关、刷写和持久环境功能 |
| 同一 X-Boot 命令的 QEMU ARM64 编译 | 通过 | `artifacts/build-qemu.log` |
| 解析器回归 | 12 项通过 | boot-v2 范围/版本、ARM64 header、DTB/DTBO、cpio 替换及恶意输入拒绝 |
| QEMU 的实际引导程序测试 | 10 项通过 | 校验、Linux 交接、Android 交接、损坏 hash、错误机型、截断 FIT、缺少/错误槽位、菜单启动、未知 OS；`artifacts/qemu/results.json` |
| ARM64 交接条件 | 通过 | 专用负载检查 x0/FDT、x1–x3=0、MMU 关闭、DAIF 屏蔽、initrd 内容及两个入口的 bootargs |
| 真实主线 Linux 到 PID 1 | 通过 | 同一 `Image.gz` 与 X-Boot initramfs 在 QEMU virt 进入 `/init`，未指定 PARTUUID 时停止且不挂载 root；`artifacts/qemu-linux/results.json` |
| AOSP 工具独立核对 | 通过 | 生成容器与 `mkbootimg` 逐字节一致；`unpack_bootimg` 三个负载回读一致；`artifacts/op8/aosp-verification.json` |
| 重复打包 | 通过 | 输入和当前引导程序不变时容器逐字节一致；`artifacts/op8/reproducibility.json` |
| Python / shell 语法及 PID 1 主机保护 | 通过 | 非 PID 1 调用 `/init` 在任何挂载之前拒绝运行 |
| OP8 显示、实体按键、UFS、Linux 根分区 | 未验证 | QEMU virt 不模拟手机硬件；Linux 根分区默认未配置 |
| Android 实际开机、AVB、OTA、完整存储共存 | 未验证/未实现 | Android 用例是 ARM64 交接负载，不能证明 Android 用户空间启动 |

QEMU 的真实 Linux 测试使用专门的 virt 设备树，将不需要的 PL061 GPIO 与 PL031
RTC 禁用：手机内核在完整 QEMU DT 的 AMBA 探测中异常，最小 virt DT 能进入 PID 1。
没有改变原始 Linux 内核、OP8 DTB 或 OP8 启动包。这一测试验证解压/DT/ramdisk/PID 1
交接，不验证 OP8 外设或根文件系统安装。

测试识别并修正了两个交接相关问题：同 EL 跳转时的 SError 屏蔽，以及测试负载在
MMU 关闭时的非对齐访问。后者修在负载编译选项 `-mstrict-align`，未借此更改内核。

输出容器为 `artifacts/op8/xboot-op8-experimental.img`，大小 **47,652,864 bytes**
（约 45.4 MiB），小于本地 OP8 配置的 96 MiB boot 容量。当前 SHA-256 及所有输入
身份以 `artifacts/op8/manifest.json`、`SHA256SUMS` 为准。无 AVB footer；不能据此
认定原厂 ABL 将接受它持久启动。

复现验证：

```sh
make test check
make smoke
make bundle
python3 scripts/verify.py
python3 scripts/linux_smoke.py
```

`configs/local-op8.json` 将 Linux kernel/DTB/initramfs、XeinOS boot 与 F74 DTBO
固定到具体哈希；源文件变化时直接拒绝打包。编译依赖系统工具链，未制作容器化
工具链锁定环境。固定时间戳与提交可以减少差异，但本记录的重复性只证明了
同主机、同输入的重复打包，未证明跨工具链的完整 bit-for-bit 构建。
