# X-Boot USB 命令控制台

X-Boot 使用 USB CDC-ACM 串口，在 Linux 主机上表现为 `/dev/ttyACM*`。这是 U-Boot 阶段的命令控制台，Android 的 `adb` 和原厂 `fastboot` 不会在这个阶段提供连接。

当前实现采用上游 U-Boot 的 `f_acm.c` 和 Snapdragon DWC3 peripheral 驱动，不导出手机分区，不开启 USB fastboot、DFU 或 mass-storage 写入接口。原有按键和屏幕仍保留，拔掉 USB 或电脑没有打开串口时启动菜单不等待电脑。

## 连接与输入

```sh
python3 scripts/usb_terminal.py --list
python3 scripts/usb_terminal.py --from-menu --command 'xboot list'
python3 scripts/usb_terminal.py --command 'xboot check'
python3 scripts/usb_terminal.py --command 'run menucmd'
```

`--from-menu` 先发送菜单的控制台快捷键 `5`，然后输入命令；已经在 `X-Boot>` 提示符时省略这个参数。脚本自动匹配实验性 CDC 设备 VID/PID `0525:a4a7` 和产品名 `X-Boot USB command console`，避免把使用相同开发 USB ID 的 Arch 登录串口误认为 U-Boot。有多个匹配设备时显式指定 `--port /dev/ttyACM0`。如果主机普通用户没有串口访问权限，需使用当前系统的串口访问方式。

在菜单里直接选择系统，也可以发送快捷键：

```sh
python3 scripts/usb_terminal.py --keys 1 --seconds 10  # Android / XeinOS
python3 scripts/usb_terminal.py --keys 2 --seconds 10  # Linux / Arch Linux ARM
```

箭头键、回车、数字快捷键由原有 U-Boot `bootmenu` 处理。进入操作系统后 CDC 会断开，Android 会按其自身 USB 配置重新连接；脚本记录这次断开；仅有断开不能证明交接成功，必须继续核对目标操作系统。

## 实现与边界

- `configs/instantnoodle.config` 开启 `USB_FUNCTION_ACM`、console mux 和 UDC remove；环境把 `usbacm` 加入 stdin/stdout/stderr。
- `scripts/usb_console.py:patch_usb_acm()` 修补上游 ACM 的无限等待：注册返回后由输入轮询推进枚举，发送每次最多一个包，主机停止消费不会冻结屏幕或按键。
- ACM disable 会清理连接状态；stop 先取消 gadget，再 remove UDC，防止将 USB DMA 留给下一个内核。启动交接必须从 console 环境中移除 `usbacm` 后调用该 stdio 设备的 stop。
- `set_usb_console_tree()` 仅修改 U-Boot control DTB，选择 SM8250 主 USB 控制器的 peripheral/USB2 high-speed 模式、已有 USB2 PHY、UTMI 替代 PIPE 时钟。Linux 和 Android 自己的 DTB 保持原配置，启动以后仍可使用它们的 USB3/DP 功能。
- 实验性 USB ID 只是本机开发设备的识别值，项目没有申请新的商用 USB VID。
- 主机 C 测试直接编译 patched ACM 核心代码并使用 ASAN/UBSAN，验证没有电脑、忙碌电脑、停止/重复停止和初始化失败；FDT 测试验证 control-tree 改动和 payload 分离；PTY 测试验证命令/转义字节不被终端改写。

## 2026-10-04 真机结果

主机 CDC-ACM 已加载，实际 `xboot list`、`xboot check`、`xboot keys` 收发通过。
旧版执行 USB 停止或内核交接时进入 CrashDump；根因是 ACM RX completion 在
endpoint shutdown 错误状态下重新排队。修复后独立停止／恢复重新枚举通过，
Android 与 Linux 分别实际开机成功，详见 [部署记录](DUALBOOT_DEPLOYMENT_20261004.md)。

`--from-menu` 会等待实际菜单，再发送 `5`，并等到 `X-Boot>` 才输入命令，
避免启动文本或嵌套菜单导致误选系统。新代码在 DTR 上升后的 50ms 暂停发送，
让主机完成 raw TTY 配置；该保持逻辑已通过主机测试，硬件长期行为仍待观察。
QSCRATCH 在停止时恢复原值，恢复控制台时重新配置 USB2；不会把该调试模式
直接留给操作系统。音量键已由用户确认可以切换菜单。


普通固化入口仍未枚举 USB；此前临时启动的 USB 成功不代表普通入口已通过。
首个 PHY 资源候选临时启动也未枚举且未固化。后续整合版已补 PM8150 三路
LDO、真实 CXO RPMh vote3、同步 TCS ACK 等待，并在 USB 初始化失败时保留
按键／显示；`xboot usb-state` 可查看 ACM 启动错误及 PHY stage/error，
`xboot usb-resume` 清理失败锁存后显式重试。Android 交接参数同时记录
`androidboot.xboot_usb_start_error`、`androidboot.xboot_usb_phy_stage`、
`androidboot.xboot_usb_phy_error`，供系统读取。主机测试通过，硬件枚举待验证。


新 provider 版本已按用户要求固化 boot_a，普通 fastboot reboot 10.5 秒后
枚举并实际收发命令：ACM error=0、PHY stage=9/error=0。旧版普通入口不枚举
问题在这次重启试验中已解决；尚未断电冷启动。证据见
`artifacts/device-trial-20261004/persistent-provider-134344/`。
