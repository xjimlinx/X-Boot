# Recovery / Fastboot 入口失败的静态复查

用户最新反馈：rec 和 fastboot 都不能进入。将两项列为未解决问题。
尚未确认这次运行的镜像身份，也没有“是否发生重启、停住或报错返回”的现场信息。
这条反馈不能自动归因于某个寄存器，也不能把之前主机测试通过解释成实机成功。

本轮只读取本仓库、保存的镜像及只读参考源码；没有连接手机、读取 USB 控制台、
发送复位命令、修改分区或运行 QEMU。没有改动 ACK/AOSP/MainlineLinux 的源码或产物。
已交付候选和回退备份保持不变，没有生成另一个未经说明的新候选。

## 已确认的源码事实

当前 X-Boot 的两个菜单项都调用 `xb_vendor_reboot()`：

- 找到 `qcom_wdt` 并 probe；失败就返回，不尝试其他 reset。
- 停止 CDC-ACM USB；失败就恢复 USB 并返回。
- PM8150 主 PMIC `0x88f` 写 GEN2 reason：recovery=1、bootloader=2，左移 1，
  保留 bit0。回读失败就恢复旧 reason，并返回。
- `wdt_expire_now()` 在本固定版本的 Qualcomm 驱动没有 `.expire_now` 回调，
  会走通用的 `wdt_start(dev, 1, ...)`，成功后调用 `hang()`。
- 只有调用实际返回时才执行 PON 回滚及 USB 恢复；`hang()` 后硬件未复位的情况
  没有有界超时，不能显示失败并返回菜单。

`tests/vendor_reboot.c` 只验证内存 mock 中的 reason/readback/rollback 和返回值处理。
它替换了 `wdt_expire_now()`，因此既不覆盖实际 `hang()`，也不能验证 ABL 路由。

源树的内嵌控制 DTB 确实有 PM8150 PON、SM8250 watchdog 和固定 sleep clock
32764 Hz。节点存在不能证明真机 probe、SPMI 访问或 watchdog bite 已成功。

## 与可运行 Android 内核的差别

只读参考：`../AOSP-OP8/kernel/oneplus/sm8250/`。

| 环节 | 当前 X-Boot | Android `msm-poweroff.c` / `qpnp-power-on.c` |
|---|---|---|
| GEN2 启动原因 | SOFT_RB_SPARE bits[7:1] | 同样的掩码与 recovery/bootloader 编码 |
| 正常带模式的重启 | APSS watchdog bite | 配置 PMIC PS_HOLD reset，再 drop PS_HOLD |
| PMIC reset 类型 | 没有按模式配置 | 根据 store-hard-reset-reason / warm-reboot 策略选择 hard/warm，并配置主/从 PON |
| IMEM restart reason | 没有写 | bootloader=`0x77665500`、recovery=`0x77665502` |
| 下载/调试状态 | 没有建立完整清理流程 | 正常重启清理 dload，并调用 SDI / PMIC arbiter 相关 SCM 路径 |
| watchdog 失败退出 | 通用 1 ms + `hang()`，无界 | 通用 Linux watchdog restart 使用约 128 ms，再等待约 150 ms 后返回 |

因此“reason 编码与 Linux 一致”只能证明一个步骤一致，不能证明整套复位流程
等价。但这些差别也**不能直接证明此次失败根因**；watchdog 本身是主线 Linux
使用的合法复位手段。是否进入其他模式、原因是否保留、ABL 读取了什么仍需证据。

主线源码参考：[qcom-pon.c](https://github.com/torvalds/linux/blob/master/drivers/power/reset/qcom-pon.c)、
[qcom-wdt.c](https://github.com/torvalds/linux/blob/master/drivers/watchdog/qcom-wdt.c)。
它们用于核对机制，固定 OP8 版本仍以本地源码和实际固件为准。

历史 ABL 字符串提到 CheckPMICRebootReason，只能支持其读取 PMIC 的可能路径。
“找不到 bootonce-bootloader 字符串”不足以证明它绝不处理 BCB；不能据此新增
misc 写入或把 BCB 当作已经排除的方向。

## 接下来需要区分的情况

| 现象 | 首先需要核对 |
|---|---|
| 没有重启，报错返回 | watchdog/PMIC probe、USB stop、PON 回读在哪一步失败 |
| 卡住或黑屏，始终没有重启 | 是否到达 generic hang；watchdog 是否配置成功及实际 bite |
| 重启后回到 X-Boot | 复位来源、reason 保留、ABL 模式选择；同时核对实际槽位和镜像身份 |
| 重启后进入其他模式 | 下载/调试状态和该模式的实际身份 |

后续修复应先增加明确的阶段诊断及有界失败返回，再按本机证据核对 PMIC reset
准备与 IMEM/SCM 路径。不能单靠更换 reason 数字、扩大写入范围或重复刷写验证。
现有 Recovery 入口是请求 ABL 加载已安装 recovery，X-Boot 没有自带 recovery
镜像；Fastboot 入口同样请求厂商 ABL，X-Boot 自身的 fastboot gadget 仍未启用。
