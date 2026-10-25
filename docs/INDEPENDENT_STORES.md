# 独立 Android／Linux 启动镜像：只读加载候选

2026-10-25：加载器代码、主机测试与 QEMU 验证已完成第一阶段；**没有连接手机、创建分区、刷写或完成 OP8 UFS 真机验收**。默认配置不启用此功能。现有 `forks/u-boot` 和旧补丁快照没有被改写；本候选位于根项目 `src/`，使用默认集成构建路径。

## 当前实现

```text
ABL → X-Boot + 内存中的原启动包（保留两个系统的回退镜像）
       ├─ 选择 Android → 按绑定的 PARTUUID 读取 xboot_android → 校验 → 停止存储 → booti
       └─ 选择 Linux   → 按绑定的 PARTUUID 读取 xboot_linux   → 校验 → 停止存储 → booti
```

每个独立启动区目前使用简单的第一阶段格式：**字节偏移 0 处放一份完整、内嵌数据的 FIT**。这还不是设计提案中的双副本、事务式更新格式。设备编号不固定为 `sdaNN`，不能仅凭分区名选中某个设备。

- 选择器 FIT 的 `/xboot-stores/android` 或 `/xboot-stores/linux` 中，用单个 `partuuid` 字符串绑定完整 GPT UUID。没有该系统的绑定时不探测存储，直接走原内存启动路径。
- 只加载所选系统。手机候选只探测 UFS 下的 SCSI 设备；QEMU 使用 VirtIO。遍历 GPT 的配置条目范围，UUID 匹配项必须唯一，并且标签恰为 `xboot_android`／`xboot_linux`。512 B 和 4096 B 扇区分别处理。
- 先读一个对齐块检查 FIT 头，再按有界长度分配 LMB 内存；上限 96 MiB，向上取整后的读取不能跨过分区或磁盘边界。再次读取时核对头部，拒绝外置 FIT data-offset/data-position。
- 复用现有的完整 FIT、目标机型、单一系统配置、ARM64、DTB 和各镜像 SHA-256 校验。Android 独立镜像的槽位必须匹配回退镜像，并继续通过 ABL 的 orange 状态和实际源槽检查。
- 读盘前加入已接受的所选系统 DT 保留内存；独立包仍需遵守同一平台内存、固件与模块契约。本阶段没有新增通用模块版本清单验证，也没有认证启动或防回滚承诺。
- 加载失败后，只有确认存储退出成功，才使用同一系统的内存回退镜像。进入内核后返回，不再自动尝试第二次内核交接。

## 控制器生命周期

上游固定版本的 Qualcomm UFS 驱动没有 remove 回调。本候选通过受版本锚点检查的 `scripts/storage_patch.py` 补入可选退出路径：关闭中断和请求队列、清除 HCE，并有限等待和回读确认；成功后才退出 PHY、释放时钟和描述符。记录并平衡 PHY 初始化引用，避免重复加载累积引用。

探测或停止失败会锁定“不允许内核交接”的状态；可能仍被 DMA 引用的镜像缓冲区不释放。失败状态不会通过重新选择菜单自动清除。主机 MMIO 模拟只验证代码顺序和错误处理，**不能证明 SM8250 上的寄存器行为或下一套内核的重初始化已经正确**。

## 重现验证

以下操作全部在主机进行，用独立输出目录，不改现有部署产物：

```sh
python3 scripts/build.py qemu --jobs 32 --storage --output build/storage-qemu
python3 scripts/build.py op8 --jobs 32 --storage --output build/storage-op8
python3 scripts/build.py op8 --jobs 32 --output build/storage-default-op8
python3 -m unittest discover -s tests -v
python3 scripts/qemu_storage_smoke.py --out artifacts/storage-qemu-NEW
python3 scripts/static_check.py --target op8 --build build/storage-op8 \
  --sources xboot xboot_storage --output artifacts/storage-analyzer-NEW
```

QEMU 测试盘由脚本合成，模拟器以只读方式打开。场景覆盖两种系统交接、重复加载、未配置绑定、所选系统隔离、UUID 格式与重复 UUID、标签、机型、系统角色、Android 槽位、哈希损坏、超大／跨分区长度、外置 FIT 数据，以及 4096 B 扇区。

`xboot check`／原菜单 Verify 仍检查内存中的回退启动包。新增 `xboot store-check android`／`xboot store-check linux` 严格检查对应独立存储，缺失或错误会返回失败；不会把回退包通过误报成独立存储通过。

## 准备绑定文件

`scripts/bind_stores.py` 接受现有 OP8 双系统 FIT 和已核实的新分区 UUID，输出单独的 `selector.itb` 及清单。要求输入 SHA-256，拒绝覆盖已有绑定和输出目录，并逐项确认回退镜像及配置的属性保持不变。它不修改 boot 分区，也不生成 GPT 或可直接刷写的 boot.img。

绑定应在存储布局与恢复方案确定后准备；示意名称不是当前手机已经存在的新分区。不要将 `linux_root`、`vm-linux_a`、Android 原有 B 槽或其他现有分区拿来充当测试启动区。

## 剩余边界

1. 临时启动下验证 OP8 UFS 的探测、只读读取、退出、Android/Linux 交接与失败恢复。
2. 核实当前 GPT／文件系统与可用空间，再制定、审查具体迁移和逆向恢复计划。
3. 实现独立启动区双副本和掉电安全的更新元数据；当前单 FIT 格式不能原地更新后直接声称断电安全。
4. 明确匹配模块、Android system/vendor/slot、开机成功与回退计数契约，以及 OTA 如何保留 X-Boot。

CPU P0 和休眠稳定性问题仍独立开放；本功能通过不等于日常可靠性验收。

## 本轮验证记录

- 功能开启的 QEMU／OP8，以及功能关闭的 OP8：三个独立目录均编译通过。
- 全部 82 项主机测试通过，新增测试含 ASAN／UBSAN、真实退出函数的失败锁定、UUID 绑定和原 FIT 属性保持。
- 17 项 QEMU 场景通过；这是测试载荷交接，不是真实 Android/Linux 系统启动，更不是 OP8 UFS 通过。
- `xboot.c` 和 `xboot_storage.c` 在 OP8 实际编译参数下通过 GCC `-fanalyzer` 与警告转错误检查。
- 基于已保存的当前 boot_a，离线替换 X-Boot 后生成未绑定独立分区的候选包：Android/Linux 的六项载荷、原控制 DT、vendor DT 均保持原字节。候选没有 AVB footer，标记为 `flash_ready=false`，没有部署。
- 证据在忽略目录 `artifacts/storage-loader-review-20261025/`；原有未提交改动保留，本轮专属差异另存为 `storage-loader-only.patch`。

参考：[U-Boot 分区 API](https://docs.u-boot.org/en/latest/api/part.html)、[驱动生命周期](https://docs.u-boot.org/en/latest/develop/driver-model/design.html)。实际接口以 `upstream.lock.json` 固定的源码为准。

## 后续授权实机接触：尚未通过恢复路径验收

用户随后明确允许在保留 fastboot 恢复能力的条件下接触手机，例外记录于 AGENTS.md。
两次仅 RAM 启动的候选均进入 X-Boot，Android/Linux 镜像 SHA-256 校验通过；
请求软件 fastboot 后 USB 失联，未观察到软件返回成功。第一轮用户用按键进入
原厂 fastboot，并从未修改的磁盘启动包恢复 Android，boot_a 和 ABL 校验值保持。

源码另补了有界 watchdog 复位等待，确认停止后才回滚 PON 和恢复 USB；停止不确定
时禁止交接内核。主机测试通过，但第二轮仍在 USB 退出后的观察盲区失联，不能认定
修好了复位。最后可见的 USB stage2 文本不等于实际卡点，之后日志本来就从 USB 移除。

本轮没有任何 store 绑定，因此独立存储 UFS 探测、读盘与退出尚未上机验证，
也没有新建分区或刷写。候选不能据此固化。先恢复手机，再分离 USB 退出与复位阶段。

### 新候选 Android 交接已通过

随后直接从 fastboot RAM 启动候选，跳过软件 fastboot 请求，执行 `xboot boot android`。
39.4 秒后 Android 完成开机，并读到专用 `androidboot.xboot_trial=storage_v3` 标记，
确认这次是候选交接成功，而不是异常重启后从磁盘启动旧包。Android/Linux 的六项
镜像数据保持原字节，仅 Android 测试参数增加该标记。此次 USB 退出后可完成内核交接，
所以前两次的 USB 末行不能作为“USB 退出必定卡死”的证据。

本次只确认 Android 分支；Linux 尚未在这份候选上启动，独立存储读取仍待验证。
用户要求后续直接在 fastboot 与候选之间推进，失败才做必要恢复，不重复启动基线。
