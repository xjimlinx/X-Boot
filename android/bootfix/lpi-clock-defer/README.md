# Android 音频 LPI 时钟初始化修复

这是 2026-10-04 已验证的内核修复，不需要替换官包音频 HAL 或声卡配置。

`pinctrl-lpi.c` 在获取 LPASS 时钟时吞掉了 `-EPROBE_DEFER`，将尚未注册的
clock provider 当成缺失的可选时钟。驱动随后成功绑定，两个时钟指针可能
永久为空；LPI GPIO 读写报告 `core hw vote clk is not enabled`，SoundWire
RX 或 TX slave 不能绑定，声卡未注册，原生音频 HAL 等待约 35 秒。

补丁在 GPIO、pinctrl、notifier 注册前获取时钟，并正确返回
`-EPROBE_DEFER`，让内核在 provider 就绪后重试。其他可选时钟缺失的
fallback 行为保留。对照试验中保留 USB 供电和补回 RCU 启动参数都没有
解决问题，相关实验已撤回。

## 已验证的对照

| 内核 | GNU Build ID | Android 完成启动 | 声卡 |
| --- | --- | --- | --- |
| 隔离重建 baseline | `9b2bdcc5b33c3687963bd70ca2b6605088556586` | 51.527 秒 | 未注册 |
| LPI candidate | `9ab44be7bc8cd3dc2afad8ee6b9a1740a8126d84` | 临时启动 16.152 / 15.598 秒；固化后普通重启 16.233 秒 | `kona-mtp-snd-card` |

candidate 已实际加载 `audio.primary.kona.so` 和
`sound_trigger.primary.kona.so`，没有上述 LPI 警告、fatal、ANR 或 WMS
timeout。这里的验收证明声卡和原生 HAL 正常初始化；不代表所有音量档、
蓝牙音频、通话或主观音质都已验收。

硬件结果由主 agent 采集，证据在 X-Boot 本地
`artifacts/device-trial-20261004/android-lpi-candidate-complete-163254` 和
`artifacts/device-trial-20261004/android-lpi-candidate-audio/verification.json`。
原始两次编译的日志、ELF、Image、System.map 和 manifest 保存在
`artifacts/android-audio-stock-audit/lpi-isolated-build/{baseline,candidate}`。

## 输入和隔离

- 源码：LineageOS `android_kernel_oneplus_sm8250`，提交
  `d5040872497a4d33a1e2a24cd613213087bdbeb4`。
- `kernel.config` 与原正常运行 boot 内的 IKCONFIG 逐字节一致：
  Clang 22、ThinLTO、SCS、关闭 CFI。
- `inherited-msi.patch` 是此前仓库已有的 PCIe MSI 释放修复。
  baseline 和 candidate 都保留它，两份源码唯一差异是 LPI 补丁。
- 工具链：AOSP `clang-r596125`，Clang 22.0.2，构建 `15071444`。
  实际编译器 `clang-real`、工具链执行文件及 make 均在
  `inputs.lock.json` 中锁定 SHA-256。
- 可选缓存：只接受锁定的 `out/op8-kernel-no-cfi`。
  缓存 Image 是 `b940c61b…` / GNU ID `e64dd5b3…`，**不是**原运行
  Image `1210cdc0…` / GNU ID `0094fe96…`。因此必须保留重建 baseline
  对照，不能称只在原运行二进制上换了 LPI。

脚本复制源码和可选输出缓存，保留时间戳，重写复制的 `.cmd`、`.d`、
Makefile 中的源码/输出路径，并重新指向隔离 `out/source`。所有受控写入
位于当前 X-Boot 的 `artifacts/`，兄弟 AOSP 源码及输出仅作为只读输入。
不调用 AOSP 原有 `build-kernel.sh`、不生成其 lock、不重置其配置，
不调用 adb、fastboot 或写入设备。

## 复现

从 X-Boot 根目录运行。首先只读核对输入，不复制、不编译：

```sh
python3 android/bootfix/lpi-clock-defer/build.py \
  --aosp-root ../AOSP-OP8 \
  --seed-out ../AOSP-OP8/out/op8-kernel-no-cfi \
  --output artifacts/lpi-repro-check \
  --check-only
```

然后用一个全新的输出目录构建 baseline，再构建 candidate：

```sh
python3 android/bootfix/lpi-clock-defer/build.py \
  --aosp-root ../AOSP-OP8 \
  --seed-out ../AOSP-OP8/out/op8-kernel-no-cfi \
  --output artifacts/lpi-repro \
  --jobs 32
```

没有该缓存时省略 `--seed-out`，使用锁定配置完整构建。源码输入可以是
上述提交的干净树，脚本会在复制树应用继承 MSI 补丁；也接受已经包含
字节相同 MSI 修复的树。其他 tracked 修改或输入哈希变化会中止。

`--prepare-only` 仅准备 baseline 隔离目录，不启动编译。输出目录存在时
脚本拒绝覆盖；准备后要重新运行完整流程，应选择另一个新目录。

执行的实际 make 参数是：

```text
make -C <isolated-source> O=<isolated-out> \
  ARCH=arm64 LLVM=1 LLVM_IAS=1 \
  CLANG_TRIPLE=aarch64-linux-gnu- \
  CROSS_COMPILE=aarch64-linux-gnu- \
  CROSS_COMPILE_COMPAT=arm-linux-gnueabi- -j32 Image
```

固定构建身份为 `KBUILD_BUILD_VERSION=2`、`KBUILD_BUILD_USER=xboot`、
`KBUILD_BUILD_HOST=xboot-host`、
`KBUILD_BUILD_TIMESTAMP=Thu Oct 1 12:22:09 CST 2026`；
隔离 `.scmversion` 固定为 `-gd5040872497a`，uname 与原系统匹配。
只构建 Image，不替换 DTB、DTBO、ramdisk 或厂商模块。

输出含两份 `Image`、`Image.gz`、`vmlinux`、System.map、配置、Build ID、
完整编译日志和 manifest。脚本检查 Image 嵌入配置，并核对两份配置与
构建身份一致。原缓存增量构建分别耗时 67.6 / 57.6 秒，链接进程峰值
约 5.9 GiB；安排与大型 AOSP Java/系统构建错峰。

新的输出路径、缓存状态或宿主工具可能改变最终 Build ID/二进制哈希。
锁定记录中的哈希标识实际验收版本，不保证任意路径完整重建逐位相同。
应以新 manifest 的 Build ID 核对实际运行内核，并重新验收 baseline /
candidate 的声卡、原生 HAL 和开机时间。
