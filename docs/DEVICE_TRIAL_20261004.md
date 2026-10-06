# 首次 OP8 菜单临时启动尝试 — 2026-10-04

用户明确授权本次例外，解除 AGENTS.md 的禁止设备访问限制，仅临时启动到
多启动菜单，验证显示和按键。不授权写分区、更换槽位或选择 OS 启动。

启动前通过 USB ADB 确认 F74 `IN2010_13.1.0.190(CN01)`、SDK 33、
内核 `4.19.157-perf+`、槽位 `_a`、verifiedbootstate `orange`、boot_completed=1。
`/proc/cmdline` 受官包权限限制无法读取，没有尝试提权。

执行 `adb reboot bootloader` 后，原厂 fastboot 确认 userspace=no、current-slot=a、
unlocked=yes。核对 F74 容器及 FIT、控制 DTB 的 SHA-256 后，执行：

```sh
fastboot -s <device-serial> boot artifacts/op8-f74/xboot-op8-experimental.img
```

发送 43,552 KiB，Sending 与 Booting 均返回 OKAY（约 1.25 秒）。没有刷写任何
分区、修改槽位或清除数据。

**这不是菜单启动成功。** 随后手机仍以 `18d1:d00d` fastboot 枚举，并继续响应
原厂 fastboot 的 `is-userspace=no`。本次 X-Boot 配置禁用了
`CONFIG_USB_FUNCTION_FASTBOOT`，故该 fastboot 响应不能当作 X-Boot 正在运行的
证据。目前无法区分固件没有交接镜像与早期执行失败返回 bootloader。
用户确认屏幕停在一加／Fastboot 标志，未进入 X-Boot 菜单，因此本次真机菜单
测试失败；没有继续要求用户测试菜单按键。

## 静态兼容检查

将 F74 DTBO 17 离线应用到本次 `instantnoodle-xboot.dtb` 时，`fdtoverlay`
返回 `FDT_ERR_NOTFOUND`。实际外层控制树缺少该原厂 overlay 所需的部分符号，
与使用官包 base DTB 6 合并成功的 Android 内层负载不同。这个明确的兼容问题
可能阻止 ABL 交接，但没有固件错误日志，不能宣称已确定此次失败的唯一原因。
核对记录见 `artifacts/device-trial-20261004/stock-dtbo-compatibility.json`。

[U-Boot 的 Qualcomm 文档](https://docs.u-boot.org/en/latest/board/qualcomm/board.html)
在部署示例中提醒避免原厂 DTBO 与控制树冲突。该示例包含擦除 DTBO，而本次只
授权 RAM 临时启动，因此没有执行它。后续适配需解决原厂 overlay 与控制树之间
的兼容问题，或实现保留原厂外层 DTB 的运行时控制树转换；不能直接套用擦除操作。

机器记录位于 `artifacts/device-trial-20261004/`。此前 AOSP 的临时启动记录也出现
过命令接受镜像但未运行所选内核的情况，这只是相关历史线索，不能证明本次原因。
未经进一步授权，不扩大为持久刷写测试。
