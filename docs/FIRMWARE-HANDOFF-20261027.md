# X-Boot → UEFI 实机交接

已在 OP8 IN2010 上临时启动，完成 **X-Boot → 独立 firmware Image → SEC/DXE →
1 MiB 载荷校验**。这不是 WinPE 启动，也没有安装第三系统菜单或刷写 boot。

用户照片显示：

```text
SUMMARY ABI=4 flags=2F exclusions=44 dynamic=0 unresolved=0
HANDOFF PAYLOAD=PASS CRC=2502BE36 expected=2502BE36 status=Success
HANDOFF FDT=00000000FF8DA000 PAYLOAD=00000000FF900000 size=100000
```

最后一行是实际地址和长度，不是错误。USB 控制台另保存了固件／载荷哈希校验、
Image=ffa80000、payload=ff900000+100000、FDT=ff8bc000，以及退出 USB 的开始阶段。
标准 booti 后最终 FDT 指针变为 ff8da000，仍在自有分配中；载荷地址保持不变。
当前配置没有启用独立存储，不能用此次通过声称 UFS 读后关闭已获验收。

## 实现与边界

- `CONFIG_XBOOT_FIRMWARE` 默认关闭。独立 `/xboot-firmware` 绑定有版本的
  `xboot,uefi-arm64-v1`，不借用 Android/Linux 角色或修改其启动状态。
- 完整 firmware Image 为 4 MiB，ARM64 text_offset=0x80000、flags=8；
  固件和有实际用途的测试载荷分别校验 SHA-256。当前仅接受 64 B..4 MiB
  的 `crc32-blob-v1`，UEFI 会在交接后完整读取它并比对 CRC，不是被忽略的 initrd。
- 早期 control DT 只增加 UEFI 工作区和映射保留的 P0 页面；原模板的导入空余保留。
  命令在分配前再次核对 LMB 已覆盖工作区和 P0，退出 USB 后复用标准 booti 清理。
- 设置 initrd_high/fdt_high 禁止将已选载荷复制到未知位置；失败返回时恢复临时环境
  并释放自有分配。没有启用 saveenv、分区写入或持久化设置。
- UEFI 的专用构建只接受 3..4 GiB 的 FDT 和载荷窗口。SEC 检查元数据、实际 RAM、
  全部保留区和活跃 FDT，才做 NoHob/MEM_RES 的仅映射操作。标准 booti 的精确
  initrd memreserve 被识别为输入自身所有权；静态保留节点或更宽的重叠范围仍拒绝。

## 修正过的封装问题

第一轮上机保留原厂 fastboot 画面、没有 USB 控制台。新增封装中的 fdt_pack
移除了原 control DT 的 65536 字节空余，早期原地导入随即无空间。
用实际失败 control DT 重放原生导入函数返回错误；保留空余的修正版重放成功。
修正版上机进入 X-Boot 并最终达到上述 UEFI PASS，验证了修正。

另处理了工作区覆盖的原厂 9fe00000 日志子区：固定上游 LMB 会拒绝重复的 NOMAP
重叠记录。仅当 firmware 工作区已明确完整覆盖该子区时，不再生成重复别名；
没有该 owner 的普通 control DT 沿用原逻辑，其他 firmware 保留范围不被跳过。

## 验证及复现

- 新固件命令的 ARM64 QEMU 合成载荷、载荷损坏、缺少早期保留区、错误 ABI：4 项通过。
- 同一启用固件命令的 QEMU 二进制，原有 Linux/Android 校验、启动与错误拒绝：10 项通过。
- 早期导入 8 项 ASan/UBSan 测试通过，含压紧空间失败反例和 NOMAP 子区去重。
- OP8 真实编译参数下 GCC 静态分析、数组／字符串警告视为错误通过。
- Windows 工程的 26 项原 SEC 测试、15 项新交接元数据边界测试、实际 AddHob 语义
  与 map-only 所有权测试通过；实机包实际 FV 仍只有批准的 14 个模块。

构建命令：`python3 scripts/build.py op8 --jobs 32 --firmware-autostart --output build/firmware-op8-v1`。
打包入口 `scripts/prepare_firmware_trial.py --help` 要求当前完整 boot、独立编译
u-boot-nodtb.bin、专用 Windows firmware Image 及各自 SHA-256。它核对原两个 OS
所有嵌入载荷和 vendor DTB 保持一致，只在忽略目录生成 RAM 候选。
`--firmware-autostart` 是本轮试验专用构建方式，不是对已安装引导的修改。

通过的 RAM boot SHA-256：
`a631655bace0fc80078dc715925db8ae11b2ca409b070a70eda5caffd72d6219`。
UEFI FD：`9b529e5e5995ff39291d7380090752fd136b3c52d83b135328772464e7828e3d`；
firmware Image：`dabf0e38948808d97bb0cb7d574a13a71c2b4fda272b9337d1d5f6c4c54601fa`。
私有证据在 `artifacts/firmware-handoff-20261027-v1/trial-v4/`。

已安装 boot_a 仍是预期的 b65eec23...；随后进入既有 Linux，只读重查七项受保护
分区哈希均匹配预期，原 Android/Linux FIT 和设置文件的哈希、大小、inode 未变。
P0 根因保持开放，不将载荷校验当作日常稳定性证明。

后续大文件路径已实现并上机读取，详见[大载荷记录](LARGE-FIRMWARE-PAYLOAD-20261027.md)。
普通 ABL initrd 仍不用于直接传递 672 MiB 数据；RAM disk/FAT 和 Windows 必需
接口仍是下一阶段，不因本轮小载荷通过而视为完成。
