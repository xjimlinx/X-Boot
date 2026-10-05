# XeinOS 配套启动器 — 2026-10-04

配套配置为 `configs/local-op8-xeinos.json`。Android 内核、ramdisk 与整组外层
DTB 来自这块主板切换 F74 官包前保存的 XeinOS `boot_a.img`，输入 SHA-256
为 `0375b50bf24d22701249267d2b4a7682995414569084983f02522e8ebf2e7e29`。
DTBO 为同一备份的 `dtbo_a.img`，SHA-256
`b80d64ff92b4e80c0efccdfcb0f46515d5b05a6f6b848bf71189d02cba3f34e0`。
这两个输入与之前已工作的 XeinOS 启动负载一致，没有使用官包内核替换它。

## ABL 与启动器的设备树

此前直接把主线控制树放到 Android header-v2 的 DTB 字段，原厂 DTBO 缺少
152 个必需符号，不能离线合并。现在 `abl_shell=android` 保留 XeinOS 原始
整组厂商 DTB，ABL 可以选择正常索引并合并现有 DTBO。启动器自己的控制树
追加到 `u-boot-nodtb.bin`，留出 64 KiB 可写空间，通过上游 OF_SEPARATE
路径发现；不将原厂驱动节点作为 U-Boot 的控制树。

早期 `board_fdt_blob_setup()` 调用原生运行时转换函数：

- 从固件传入的 `/memory` 取得 RAM banks，保持 64 位地址，不在镜像中固化容量。
- 保留 `/chosen` 的启动参数、安全状态与 initrd 地址，保留内部 console 路径。
- 转交固件 memreserve 及所有静态 reserved-memory 范围；多段 reg 拆为独立节点，
  避免上游只保留第一段。导入的节点不带厂商 compatible 或 phandle。
- 使用固件实际的 cont_splash 分配更新两个 framebuffer reg，支持 OP8 厂商符号
  `cont_splash_memory`；不假定固件沿用模板地址。

遇到不支持的地址/长度、溢出、非法 initrd 范围、过小的屏幕缓冲区或内部树空间
不足时停止初始化，不能将这样的结果视为成功启动。

## 验证与真机状态

27 项主机回归通过，新增原生转换测试启用 ASan/UBSan，覆盖高于 4 GB 的地址、
initrd 范围、保留内存多段传递、显示缓冲区与失败路径。使用真实 XeinOS 厂商树
和模拟 ABL RAM/initrd 信息的额外主机验证通过，原始厂商显示分配也能导入。
这不是实际固件运行时参数的验证。QEMU 原有 10 项引导与菜单用例重测通过；
QEMU 不执行 Qualcomm 板级运行时转换。

产物 `artifacts/op8-xeinos/xboot-op8-experimental.img` 已完成 AOSP 打包逐字节、
解包与哈希核对。机器记录见 `xeinos-integration-check.json`。

首次使用这一配置临时启动时，Sending/Booting 返回成功，手机 USB 产生 remove/
unbind 事件，随后原厂 fastboot 不再响应。这与之前立即仍停在 fastboot 的
尝试不同。用户随后确认 X-Boot 菜单已显示，电源键能选择 Android；音量加减
没有响应。选择后出现 Starting kernel，随后返回 fastboot，未确认 Android
完成启动。记录位于
`artifacts/device-trial-20261004/xeinos-shell/`。

上述菜单试验时手机用户空间仍是 F74 官包。用户随后明确批准恢复 XeinOS 并
测试完整启动。已核对并恢复当前主板的 super、boot_a、dtbo_a、recovery_a、
vbmeta_system_a、vbmeta_a，六项 fastboot 写入均成功，未清除 userdata、
未修改 persist，也未自动重启。记录位于
`artifacts/device-trial-20261004/restore-xeinos-031223/result.json`。

音量键的 PMIC GPIO 输入读取偏移已从 0x08 修正为 0x10，与 Linux 驱动一致，
同时保留固件设置的输入上拉并传递方向设置失败。原生测试验证输入状态、
上下键 GPIO、输入偏置与失败路径。修复后产物尚待真机按键验证。

为遵守完全静音要求，额外制作临时诊断 ramdisk，只增加
`system/etc/ramdisk/build.prop` 的 `ro.hardware.audio.primary=default`。
原始 CPIO 条目逐一核对不变，LZ4 压缩往返通过，基线镜像保留原内核、DTB、
cmdline 和加载地址。恢复的 vendor 确实含 audio.primary.default.so，静态核对
与当前构建的静音 stub 哈希一致。该变体不刷入分区，仅用于当前开机验证。
诊断变体配置为 `configs/local-op8-xeinos-silent.json`，产物位于
`artifacts/op8-xeinos-silent/`。

## 恢复后基线启动

首次诊断基线启动已经进入 Android init，但 F74 留下的数据密钥无法解密：
`keystore2 createOperation` 错误 -38，`decryptWithKeystoreKey failed`，随后
`init_user0_failed` 重启 recovery。日志说明系统/vendor 挂载成功，问题在
userdata，而不是将“Booting OKAY”当作完整开机成功。

用户另行明确批准清除当前数据继续测试。使用 XeinOS recovery 的
`--wipe_data --show_text --reason=xeinos_restore_authorized` 执行标准数据重建，
核对 `Data wipe complete.` 后再返回 bootloader；没有执行 GPT 写入或修改
persist。单独记录为
`artifacts/device-trial-20261004/xeinos-baseline-silent/authorized-wipe-result.json`。

随后再次临时启动静音基线，约 35.8 秒 ADB 确认：

```text
ro.hardware.audio.primary=default
sys.boot_completed=1
ro.bootmode=normal
ro.build.display.id=XeinOS-OctoberZwei-20261001.01
ro.build.version.sdk=37
```

记录为 `artifacts/device-trial-20261004/baseline-032617/result.json`。
这是原 XeinOS 内核/DTB 的临时基线启动，尚不能代表经 X-Boot 交接的启动。
音量、触控/锁屏/充电提示音也在基线系统内作静音设置，静音诊断模块继续
保留用于菜单后的 Android 入口。

该阶段新修复菜单已临时启动，后续用户确认音量键仍不响应。
`scripts/device_trial.py` 支持设备枚举期间的超时重试；临时启动命令发送超时
不会自动重复发送。该脚本不刷写、不清数据，仍须在获得相应设备测试授权后使用。

## Keymaster 版本字段与崩溃回退

匹配 userspace 的初次 X-Boot 交接仍得到 keystore 错误 -38。检查发现外层
boot header 的 OS/补丁字段为零，而原 XeinOS boot 字段为 `0x18000184`
（厂商启动头 Android 12.0.0 / 2024-04，与系统显示 Android 17 是不同字段）。
打包器改为原样保留 Android 输入字段，经官方打包器逐字节验证和回归通过。
再次菜单试验中，pstore 确认 `cryptfs init_user0` 成功，不再卡数据解密。

用户随后看到系统进入，但不能据此认定菜单完整交接成功：启动原因是
`kernel_panic,null`，当前 cmdline、DT 索引和诊断音频属性表明系统使用了原
boot 回退。上一轮约 26.57 秒 NPU 工作线程触发空指针，调用栈为
`devfreq_suspend_devbw → npu_disable_core_power → npu_load_fw_work`，之后
自动重启。日志另报 `Incorrect DDR type value -2`，正常原 boot 的
`/memory/ddr_device_type` 则为 7。记录见
`artifacts/device-trial-20261004/menu-os-version-success/`；目录名不是成功声明。

当前增加两阶段 DDR 类型转交：固件树 → U-Boot 内部控制树 → Android 入口
树，同时保留 `msm_drm.dsi_display0=` 的固件屏幕选择参数。新增
`androidboot.xboot=1` 标记，后续只有系统实际报告该标记才能确认菜单直接
交接完成；普通原 boot 回退的 boot_completed=1 不算成功。DDR 属性长度
异常会拒绝，主机 ASan/UBSan 用例覆盖存在、缺失和非法长度。重新构建后
27 项主机测试、10 项 QEMU 测试及官方 mkbootimg 独立核对通过。

真机本轮已同时确认 `sys.boot_completed=1`、`ro.boot.xboot=1`、
`ro.hardware.audio.primary=default`、`init.svc.bootanim=stopped`，用户确认进入系统。
因此本轮是 X-Boot 直接交接到 XeinOS，不是原 boot 回退。临时启动发送完成到
脚本观察开机完成约 120.6 秒，其中包含用户停留菜单及确认按键的时间，不等于
Android 本身的启动耗时。记录见 `menu-033934/result.json` 和
`ddr-panel-trial/verified-result.json`（均位于 `artifacts/device-trial-20261004/`）。
音量键用户反馈仍不响应，尚未修复；Linux 完整启动需独立根分区。

复现构建与离线验证：

```sh
python3 scripts/build.py op8 --jobs 32
python3 scripts/build.py qemu --jobs 32
make test check
python3 scripts/qemu_smoke.py
python3 scripts/package.py --profile configs/local-op8-xeinos.json --output artifacts/op8-xeinos
python3 scripts/verify.py --output artifacts/op8-xeinos
```
