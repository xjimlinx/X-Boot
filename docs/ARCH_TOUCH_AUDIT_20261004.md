# Arch 触摸与 BTF 审计（2026-10-04）

本轮在主机检查参考文件并制作模块包。设备操作由主 agent 执行；本审计未联系手机、未运行 make、未修改兄弟源码。下面区分主机验证、主 agent 提供的设备证据及尚未实测的桌面配置。

## 已确定的触摸故障

主 agent 的 `artifacts/dualboot-half/arch-touch-bpf.log` 表明：原先内核拒绝 `s6sy761` 与 `i2c_qcom_cci` 模块的 split BTF（`BTF: -22`、`BPF: Invalid name`），输入设备只有 gpio-keys。`uname -r` 同为 `7.2.5-op8-mainline` 并不足以证明模块属于同一构建。

主 agent 实测运行内核 `/sys/kernel/btf/vmlinux` SHA256：

`5e0bec150a833efbe772b6a393d8382edbbd5d9542f4500e2969711f78d500c3`

它与当前参考 build/vmlinux 的 `.BTF` 相同。主 agent 复制该 build 的 evdev/s6sy761 后只去 debug、保留 BTF，真机 insmod 成功，出现 s6sy761/input/event1，无 BTF 错误。这是硬件端证据；完整模块包尚需由主 agent 安装后检查。

后续主 agent 已安装完整匹配模块，用户确认触摸恢复。随后经重启到 bootloader 再临时启动 Linux，完整模块自动加载通过：s6sy761 出现在 event3，BPF/BTF 加载错误为 0，Plasma 运行。证据为 `artifacts/dualboot-half/linux-reboot-success.json` 与 `linux-reboot-matched-success.log`。这是重启验证，尚未验证断电冷启动。

参考源位于兄弟目录 `../MainlineLinux-OP8`。旧原始 6GiB 镜像是 `artifacts/arch-rootfs/archlinux-in2010-rootfs.ext4`，SHA256 `f81ace652dc84da55e91b88b4b7eb0eb1f9d59652a0769bf5a5fcc0a61f39764`。

s6sy761 三份模块的 `.text`、`.modinfo` 相同，而 `.BTF` 不同：

| 模块来源 | split .BTF SHA256 |
|---|---|
| 旧 6GiB 镜像 | `b0fac5a93b2d19b133bef01a06a76b15e1742943d20c4292b8561801aff07acf` |
| 当前 build / 当前发布 modules-root | `107c6df8504e38002ca33d9c7611490cc0f8b824e5c7ac7210d1ab82d303658f` |
| 历史 build/7.2.5-op8-mainline-modules.tar.zst | `346c92f6fa8c0cacdfac192eeb54f2c0db940c2deb9fd5e7f21815ab64c9b213` |

不能用历史 tar 的文件名或 vermagic 判定兼容，不能删除 `.BTF` 掩盖错误。完整证据是 `artifacts/arch-touch-audit/touch-module-sections.json`。

## 对应完整模块包

产物：`artifacts/arch-touch-fix/7.2.5-op8-mainline-matching-modules.tar.zst`。

- SHA256：`7deeacb3f06706934e40c3badbcd9ae591b1a1df48dd16859534006aaaa4dd1d`
- 大小：15,168,339 bytes。
- 模块数：563，严格按当前 build/modules.order，不包含额外旧构建模块。
- 来源：参考仓库 `artifacts/linux-7.2.5-op8/modules-root/lib/modules/7.2.5-op8-mainline/kernel`。
- 每个压缩模块解压后，与 build 中对应 `.ko` 的全部已存储 SHF_ALLOC 段及 `.BTF`、`.BTF.ext`、`.modinfo` 比较，一致；允许 strip debug 导致完整 ELF hash 不同。
- 元数据 modules.order/modules.builtin/modules.builtin.modinfo 从 build 只读复制；只在本仓库副本执行 depmod，exit0，0 warning。
- 无 build/source 软链。共 577 个普通文件；tar 解包后逐个 SHA 验证通过。

可复现导入脚本现整理为 `scripts/prepare_matching_modules.py`，支持 `--output` 指定新的本仓库 artifact 目录及必须显式提供 `--running-btf-sha256` 设备实测证据。旧 artifact 脚本保留作本次构包历史，不作为复现入口。逐文件清单为同目录 `matching-modules-manifest.json`，独立 tar 验证为 `bundle-verification.json`。脚本遇到已有目标树拒绝覆盖；重做可用新的输出目录。脚本先将 vmlinux 复制到自己输出，objcopy 对副本使用显式独立 ELF 输出；不对兄弟输入运行 objcopy/strip/depmod/make。

整理后的脚本已实际在 `artifacts/arch-touch-fix-repro` 重新运行，563 个模块及 depmod 验证通过。tar 中新生成索引的文件时间不同，因此历史包与复跑包的整体 SHA 可以不同；逐文件内容锁由各次 manifest 记录，不宣称 tar 字节可重复。脚本只拒绝覆盖现有目标，新的 `--output` 可重复准备。

`scripts/prepare_arch_root.py` 默认要求本仓库 matching manifest/fullmodules；复制根镜像之前校验全部文件锁定 SHA 和 BTF 证据，仅删除复制根内该 release 旧模块树、写入精确模块及 depmod 索引，逐文件提取复核并检查无旧 `.ko`/build 软链残留。5 项回归在临时小 ext4 上实际执行，通过输入篡改/额外旧模块/错 BTF/路径及软链拒绝、旧树替换及无关 credential/其他 release inode 保持。随后已在 `artifacts/arch-dualboot-matched/` 重新生成完整 6GiB 根，模块逐文件检查、离线 e2fsck 和 sparse 回读通过，证据为该目录 `manifest.json`。手机采用匹配模块增量安装，无须重复刷入此完整根。

tar 根是 `lib/modules/7.2.5-op8-mainline`。主 agent 可先解到独立临时目录，核包 SHA 后替换这一 release 的模块树，再在目标系统执行 depmod；不要整树替换 `/usr/lib`。不要保留旧 release 树内同名 `.ko` 与新 `.ko.zst` 两份，也不要误动其他 release、固件、根分区/GPT或 Android 槽。

触摸驱动 `sources/linux-sm8250-7.2.5-op8/drivers/input/touchscreen/s6sy761.c` 不调用 request_firmware，本故障不需要搬入独立触摸固件。其他子系统固件不属于此次修复范围。

## Linux DTB 没有改变触摸节点

实际 e4a payload 的 `artifacts/op8-usb-fixed/linux-fdt.bin`，SHA256：

`29358cf0106cf021831e94930272887710f7ca5fa42894ed60922ebeeee65158`

从参考发布 DTB（SHA256 `099618176c5b2c365969aa4248c4c48fce549752badc889513c46cc0d2a5fa2b`）仅将 `/sound/status` 改为 `disabled` 并 pack 后，与上述 payload 逐字节相同。验证文件：`artifacts/arch-touch-audit/dtb-verification.json`。无触摸节点、I2C、电源/中断配置变化；无需用另一整份 DTB 修当前问题。

## Sep15 部署配置未写回旧镜像

`artifacts/arch-touch-audit/overlay-image-comparison.json` 对 35 个相关普通文件进行只读 debugfs 提取/hash比较：32 个缺失，3 个已有且一致。原镜像的内容不等于后来通过部署脚本写到旧手机的配置。

应与触摸硬件故障分开处理的最小候选：

| 文件/配置 | 旧镜像状态 | 作用与边界 |
|---|---|---|
| `/usr/local/bin/op8-plasma-session` | 缺失 | Mobile/Desktop 会话选择及仅对相应会话更新 KWin InputMethod；避免 desktop 继承 mobile 环境 |
| `/usr/local/share/applications/op8-plasma-keyboard.desktop` | 缺失 | `env -u QT_IM_MODULES /usr/bin/plasma-keyboard`；解决 Mobile 键盘被全局 Fcitx 选择覆盖 |
| `/usr/local/share/wayland-sessions/op8-plasma-mobile.desktop`、`op8-plasma.desktop` | 缺失 | 使用上述 dispatcher；须保留现用户选择，不自动切会话 |
| `/etc/environment.d/20-fcitx.conf` | 缺失 | Desktop Fcitx 环境；只能与 Mobile 的单进程去覆盖入口成组导入 |
| `/etc/sddm.conf.d/10-op8.conf`、`/usr/share/sddm/themes/op8-breeze/` | 缺失 | 触摸登录及 Qt Virtual Keyboard；配置与其主题必须成组，不能引用不存在主题 |
| greeter 的 input/seat 组 | 未加入 | 原镜像 xein 已在 input，greeter 不在 input/seat；须仅追加 greeter 组，不覆盖整个 group 文件 |

兄弟 `docs/MOBILE-KEYBOARD.md` 记录 Sep15 用户确认当会话键盘实际输入成功，但下一次完整登录尚未复测。因此导入这些配置不能称为本次冷启动登录/键盘已验证。

可选项与排除项：

- 新 `/usr/share/sddm/themes/op8-touch-login/` 亦缺失，但 `docs/TOUCH-LOGIN.md` 明确它只部署、未启用及未完成真机验证，不应作为紧急触摸修复默认启用。
- 两个 Plasma Desktop 锁屏 patch 的目标 `/usr/share/plasma/shells/org.kde.plasma.desktop/contents/lockscreen/{LockScreenUi,MainBlock}.qml` 在此旧镜像均不存在。先确认是否安装对应 Desktop 包，不能盲打 patch；不混用 Breeze look-and-feel 路径。
- `/var/lib/op8-plasma-session/mode`、mode 切换 sudoers/desktop entry 可随将来的会话选择功能成组导入，但不能覆盖现有用户模式。
- 不复制整个兄弟 overlay。特别保留 X-Boot 对 `op8-mark-slot-successful` 的 mask、独立根 PARTUUID grow guard、USB handoff 和所有音频 mask；不可导入旧槽标记/grow 服务破坏双启动。
- 蓝牙、代理、壁纸工具与本次 touch/BTF 问题无因果证据，不扩大处理。

## 审计操作失误与证据边界

本审计最初提取参考 build/vmlinux `.BTF` 的 objcopy 调用省略了独立输出 ELF 参数；objcopy 会原地重写输入。同类 s6sy761 分段提取也触碰了参考 build 的 `.ko`。已向主 agent 报告并停止此做法。这违反兄弟只读约束，不能以读取目的声称文件未被改写。

观察到 vmlinux mtime 为 11:30、s6sy761.ko mtime 为 11:31；这些 inode 文件时间和审计记录的整体 ELF SHA 不再代表原始审计前文件状态。没有编辑兄弟 source code；代码/BTF/modinfo 等段与发布模块一致、且运行 BTF 一致，可以支持模块兼容结论，但不构成原始完整 ELF 未变化的证据。没有回写修复或恢复 mtime，避免进一步改变参考。后续完整模块包只读输入，所有变换仅作用于本仓库副本；section 比较使用纯 Python ELF 读取而非可能写输入的工具调用。
