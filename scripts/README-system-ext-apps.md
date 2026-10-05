# Settings / Launcher / 可选 XeinCamera 固化候选镜像

`build_system_ext_apps.py` 只在 X-Boot 新建的 `artifacts/` 目录写文件，不调用设备工具、Soong 或修改 AOSP 源/输出。实际手机读出的 system_ext 是 EXT4；保持这个格式，不将旧构建镜像当作当前基线。

输入必须是当前完整 system_ext_a（raw 或 Android sparse，包含 AVB footer），以及最终已编译签名的 Settings.apk、Launcher3QuickStep.apk。三个输入分别要求明确 SHA256。脚本检查新旧 APK 的包名和签名证书相同、ZIP CRC 正常且含 dex。

最初已确认基线（历史记录，实际更新必须使用手机当前完整镜像）：

- 路径：`../AOSP-OP8/out/xeinos-lab-rom-integration-20261004/current-system_ext_a.img`
- SHA256：`432eac4517d50575f8560d53fca2a08425253af17953efce2d12f8eb41305efb`
- 逻辑长度：289406976 bytes；原 EXT4：68296 × 4096 = 279740416 bytes，free blocks 为 0。
- AVB：system_ext / NONE / SHA256 / FEC2 / block4096，原 salt、flags、rollback、release string 均保持。
- 文件清单：301 entries；两个 APK 均独立 regular inode，没有旧 oat/vdex/art 文件。

运行（最终 APK 的路径和 SHA 由实际编译产物替换，不使用旧 Settings 冒充新版本）：

```bash
python3 scripts/build_system_ext_apps.py \
  --base ../AOSP-OP8/out/xeinos-lab-rom-integration-20261004/current-system_ext_a.img \
  --base-sha256 432eac4517d50575f8560d53fca2a08425253af17953efce2d12f8eb41305efb \
  --settings /absolute/path/to/final/Settings.apk \
  --settings-sha256 FINAL_SETTINGS_SHA256 \
  --launcher /absolute/path/to/final/Launcher3QuickStep.apk \
  --launcher-sha256 FINAL_LAUNCHER_SHA256 \
  --out artifacts/system-ext-apps-final
```

可添加 `--inspect-only` 做完整输入/身份/元数据清单及删除计划审计，不产生重建镜像。输出目录必须尚不存在，重跑请换一个目录。

添加新的独立相机时，在同一命令追加 `--camera /absolute/path/to/final/XeinCamera.apk --camera-sha256 FINAL_CAMERA_SHA256`，两参数必须成对出现。Camera 输入也先复制到输出目录锁定，再在流程结尾复核原输入 hash。这里只允许首次新增 `/app/XeinCamera` 和 `/app/XeinCamera/XeinCamera.apk`；若基线已含该应用则停止，不猜测更新方案。相机包名必须精确为 `org.xeinos.camera`，真实 `apksigner verify` 必须通过，不允许 shared UID、自定义权限或 uses-permission-sdk 变体，manifest 的 requested permissions 必须仅有 `android.permission.CAMERA`。新应用保存在普通 `/app` 下，保留原 GCam 与 WebView 引擎。

这次新增相机准备使用的基线是 `artifacts/system-ext-xeinlab-homepage-20261004/system_ext_a.img`，SHA256 `8bc18b7e19d0cc43fb51a7e1d9d4209c25026d5145c75dbdb51e98073728944f`，长度 289406976 bytes，EXT4 free blocks 1217（4096 bytes/block）；301 个原条目。最终 APK 必须使用实际 Soong 成品及其 SHA，不将独立测试 APK 当作部署成品。仅更换 Settings 时，Launcher 参数仍传入已核对的当前 Launcher，脚本全量比较可证明其内容保持。

构建时保留基线副本 `system_ext.rollback.img`，在另一副本删除内容真正改变的旧 APK 以释放块；输入 APK 内容相同则不重写、不重新分配 inode，保持 Launcher 等未改应用的整个 inode 记录。只允许额外删除两个 app 下 `oat/{arm,arm64,x86,x86_64}/{Settings,Launcher3QuickStep}.{odex,vdex,art}` 中与所属 APK 同名的实际文件；遇到其他预编译文件或 hardlink 则停止。当前实际删除清单为空，不删除目录。

每次写 APK 前检查可用块，保守预留 extent/xattr 额外块。必要时仅在原逻辑长度与 AVB 最大 payload 范围内增加 EXT4 内部 blockcount；保持 UUID、blocksize，不改变分区或 super 布局。无法容纳时在写入新 APK 前失败。原始镜像及 rollback 不受候选失败影响。

**使用 Camera 参数时禁止任何内部扩容，也不调用 resize2fs**：保留原 filesystem block_count 和所有逻辑分区尺寸。容量计算包含实际改变的替换 APK、相机 APK、128 个安全块及一个新目录块；不足即停止。失败最多影响私有候选的旧 APK 删除，不修改原始镜像/rollback，也不写入新的目录或 APK。

写后恢复 APK 和受影响父目录的 mode、uid、gid、project、flags、generation、version、extra_isize、完整 raw atime/ctime/mtime/crtime（含纳秒/epoch 扩展）、所有原 xattr（含 SELinux）。`ext4_app_inventory.py` 从 debugfs 的真实 inode/目录记录及二进制 ea_get 读取元数据，逐个 dump 所有 regular inode 校验内容 hash；不信任普通主机解包后的所有权/标签。所有未替换文件的内容、元数据、symlink 目标与 hardlink 分组须相同。移除预编译文件造成的目录长度变化只允许发生在对应父目录。

新 Camera 目录/文件的可信模板分别为原镜像 `/app/OP8ServiceSettings` 及其 `OP8ServiceSettings.apk`，模板必须已经是 root 0:0、目录 0755 / APK 0644、唯一 `u:object_r:system_file:s0` 标签，目录 nlink2 / APK nlink1，拒绝不匹配的模板。恢复模板的完整可恢复元数据；新目录大小亦须与模板相同。恢复 `/app` 原元数据但不伪造 link_count：只有实际新增一个直接子目录时，严格允许该父目录 nlink+1，要求其原 size 保持，其他字段不变。所有未替换/删除的原 inode ID 也须保持。目录增长、其他新增路径、其他原元数据/内容改变均拒绝，e2fsck -fn 必须成功。`preservation.json` 单独记录精确 additions、父目录结构验证与新应用元数据校验。

原 AVB 参数重建 hashtree/FEC，`verify_image` 校验 hash tree。其上游实现不检查 FEC，所以脚本在基线与最终候选均用真实 `fec --encode` 重新编码 payload+tree，逐字节比较存储的 parity。最后 img2simg/simg2img 往返 raw SHA 必须相同，再复核全部输入与 rollback 未改变。

这是输入锁定、操作与文件级结果可复现的流程；debugfs/resize2fs 的 superblock 写入时间可能变化，未声称镜像逐字节可复现（manifest 明确 `byte_reproducible:false`）。

关键输出：`plan.json`（输入、工具/脚本 SHA、证书、删除白名单）、`preservation.json`（全清单差异）、`manifest.json`（仅通过全部检查才生成）、`system_ext_a.img`、`system_ext_a.sparse.img`、原始 rollback、完整 commands/logs/前后 inventory。Manifest 始终 `deployed:false`、`device_operations:false`；生成候选不能称为手机固化成功。

Host 检查：

```bash
python3 scripts/test_system_ext_apps.py -v
```

测试使用真实 Android debugfs、mke2fs、resize2fs、e2fsck、avbtool、fec，覆盖删除白名单、hardlink/symlink/二进制 SELinux/纳秒时间保持、内部扩容、容量不足写前拒绝和损坏 FEC 检出。新增相机测试使用真实 EXT4 与真实 aapt2/apksigner（公开 Android build testkey，host-only 占位 dex，不部署）：精确新增路径、父目录 nlink+1/size 保持、原 inode ID 保持；拒绝未知路径、错误权限/包名/shared UID/未签名 APK、不可信模板和容量不足，断言 Camera 路径不会调用 resize2fs。只在 X-Boot artifacts 的临时目录运行。
