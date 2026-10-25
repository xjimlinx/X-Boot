# X-Boot 源码检查与功能更新（2026-10-12）

本轮范围：X-Boot 源码、主机编译、静态分析和内存模拟单元测试。没有访问手机、
启动 QEMU、打包 boot 镜像、修改分区或槽位，也没有修改兄弟仓库。
进入本轮时 `src/xboot.c` 和 `docs/DESIGN.md` 已有未提交的诊断改动；予以保留。

## 上一个 agent 做到哪里

当前基线为 `main` 的 `1cf619d`；菜单设计器分支已经合并。10 月 7 日交接文档
里的“分支未合并”是当时的记录，不能用于判断现在的分支或手机状态。

仓库历史记录显示五五双系统已部署：Android userdata 与独立 `linux_root`
各约 109.9 GiB。Android 开机、Arch 图形桌面、触摸、图形菜单和 USB CDC-ACM
控制台有历史验证记录。Android LPI 音频时钟 deferred probe 修复后记录了约
16 秒的 kernel-to-boot-complete。Reboot/Shutdown 有历史成功记录；断电冷启动、
A/B 回退原因仍有未解决问题。以上是读取保存记录，**没有重新验证当前手机**。

## fastboot / recovery

旧代码调用 `wdt_reset()`；固定版本 U-Boot 的 `qcom_wdt_reset()` 只写
`WDT_RST=1` 来喂狗，不会重启 SoC。旧记录里“尝试了 watchdog warm reset”
不能作为实际发生过 watchdog 复位的证据。

新代码使用 `wdt_expire_now()`：该版本的 qcom_wdt 没有 `.expire_now`，由
watchdog uclass 启动 1 ms 超时后停止调度并等待复位。任何返回都视为失败。
执行前确认 QCOM watchdog，停止 USB gadget，写入 PM8150 GEN2 PON 原因并
校验回读；失败时恢复旧原因和 USB 控制台。无法读取旧原因时不盲目清零。
不使用 PS_HOLD 冷复位兜底，不写 BCB / A/B 元数据。

编码来自可工作的 AOSP-OP8 内核 `qpnp-power-on.h`、`qpnp-power-on.c` 和
`msm-poweroff.c`：recovery=1、bootloader=2，GEN2 写 PON base+0x8f 的 bits[7:1]。
`xboot recovery` 请求 ABL 进入已安装的 recovery，不创建或覆盖 recovery 镜像，
也不请求 wipe。历史分区/部署记录中存在 recovery_a 的恢复操作。

这是**源代码修复候选**；PMIC 复位策略、原因能否在 watchdog reset 后保留、
ABL 是否进入指定模式都需要以后单独的硬件验证。当前没有该验证，也没有运行
fastboot 命令。X-Boot 自身的 fastboot gadget/fastbootd 仍未启用。

上游说明 Qualcomm 手机的 fastboot 尚无 UFS 后端；不能仅开启
`CONFIG_FASTBOOT_FLASH` 就得到可刷 OP8 的实现。
参考：[U-Boot Qualcomm phones](https://docs.u-boot.org/en/latest/board/qualcomm/phones.html)、
[U-Boot Fastboot](https://docs.u-boot.org/en/latest/android/fastboot.html)。

## 设置界面与安静启动

主菜单保留原 1–8 快捷项，增加 9=Recovery、A=Settings；0/Esc 仍进入控制台。
设置页的 0/Esc 与 Back 返回主菜单；返回后不会重新启动倒计时。
图形模式和文本模式均使用同一设置命令。

| 设置 | 行为 |
|---|---|
| 默认系统 | Android → Linux → 上次选择 → Android；没有有效历史时回到 Android |
| 记忆选择 | 记录已校验、准备交接的启动请求；不代表目标 OS 启动成功 |
| 倒计时 | 3/5/10/15 秒或关闭；控制台也可设置 0 秒 |
| Quiet | 抑制校验/交接阶段 U-Boot 正常输出；内核使用 `quiet loglevel=3` |
| 图形菜单 | 切换图形/文本菜单 |
| Reset | 恢复 Android、3 秒、quiet/remember 关闭、图形开启并清除历史 |

Quiet 删除互相冲突的 quiet/debug/ignore_loglevel/initcall_debug/loglevel 参数，
保留 console、root、PARTUUID 和 androidboot 参数；交接返回或前置校验失败时恢复
控制台并显示失败。不会修改原内核或 initramfs。U-Boot 更早的启动横幅以及
Android/Linux 用户空间输出不受此设置控制，不宣称全链路无文字启动。

默认项同时用于高亮、倒计时执行和零秒启动。旧 U-Boot 菜单将默认执行项写死为 0，
现在三条路径一致。倒计时文字会显示 Android 或 Linux；渲染器根据实际条目数
计算倒计时/过渡页布局，11 项菜单的 Settings 卡片与倒计时区域不会重叠。
旧 9 项烘焙主题仍保留配色，但不把旧 Exit 名称或位置高度套到 Recovery/Settings。

**设置全部在 RAM 中。** `ENV_IS_NOWHERE` 没有保存环境的持久化后端，跨重启记忆
尚未实现。`xboot_default=last` 和 `xboot_remember=yes` 只在当前会话里生效。
源码 `src/xboot.env` 是编译默认值，修改它可固定下一次构建的默认系统、quiet 等；
本轮没有打包或部署这样的镜像。

控制台参数示例（仅说明固件接口，本轮未在手机执行）：

```text
setenv xboot_default linux
setenv xboot_menu_delay 5
setenv xboot_quiet yes
setenv xboot_remember yes
setenv xboot_default last
xboot settings
```

持久化的后续方案：先实现只读 UFS 块设备与独立配置解析；由 OS 在未来明确授权的
专用 X-Boot 配置位置写入带版本、校验和的记录，X-Boot 只读导入。不要占用 misc 的
BCB/A/B 元数据、persist 或 Android 的加密 userdata，不依赖两个 OS 的环境格式。
需要支持原子更新、损坏回退默认值、未知版本拒绝和手动绕过坏配置。当前只留内存
设置接口，未增加磁盘读取/写入路径或新的 GPT 分区。

## 后续可以做的功能

| 功能 | 可先做的主机工作 | 后续依赖 |
|---|---|---|
| 一次启动的参数编辑 | 结构化选择 quiet、诊断、Linux 救援模式；限制参数长度和保护 root/slot | 系统侧救援模式约定 |
| 缺失系统自动禁用 | 从已校验 FIT 显示 unavailable，不允许倒计时选择缺失项 | 主机可验证 |
| 启动失败结果页 | 显示错误阶段和返回菜单，避免无人值守重复失败 | 主机可验证 |
| 持久化设置/上次选择 | 版本化格式、校验、损坏回退和只读加载接口 | UFS 读取及专用配置位置 |
| 多主题/夜间模式 | 现有 canvas 和设计器可复用 | 主机可验证 |
| 原生 fastboot 下载启动 | UDC 与 CDC-ACM 互斥、LMB 缓冲区保护、协议测试 | USB 真机验证；刷写另需 UFS 后端 |

## 本轮验证

输出单独放在 `artifacts/host-review-20261012-015332/`，不覆盖已有部署产物。
构建脚本增加 `--output`，静态分析增加 `--build/--output`，用于隔离主机检查。
最终结果见同目录 `host-tests.log`、`op8-build.log`、`qemu-build.log` 和 `static/`；
QEMU 目标仅编译，未运行模拟器。没有形成新的硬件验证结论。

| 检查 | 结果 |
|---|---|
| 主机测试（含内存 mock、ASan/UBSan） | 69 项通过 |
| OP8 与 QEMU ARM64 目标构建 | 均通过，仅编译 |
| GCC `-fanalyzer`、数组/字符串边界与未初始化检查、`-Werror` | xboot/settings/menu/canvas 在两套配置下均通过 |
| Python 语法、initramfs shell 语法、diff 空白检查 | 通过 |
| 主机菜单预览 | 已查看，11 项主菜单与设置页文字、图标、倒计时分布正常 |
| 手机 / QEMU 启动 / fastboot / recovery / 跨重启记忆 | 本轮未执行；跨重启记忆未实现 |

默认配色的主机渲染预览：[主菜单](../artifacts/host-review-20261012-015332/main-menu.png)、
[设置页](../artifacts/host-review-20261012-015332/settings-menu.png)。
