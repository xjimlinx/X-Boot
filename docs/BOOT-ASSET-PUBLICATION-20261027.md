# Windows 启动载荷的受限发布

已通过现有 Linux7.2.5-op8-mainline 的 USB SSH，将新文件
`/boot/xboot-store/windows-winpe-fat-dcb67cebfb8e7bee.img` 发布到既有私有启动目录。
文件大小704643072字节，SHA-256 为
`dcb67cebfb8e7bee88729d9bf8373e4e388fd085012f99d7229034243beda50e`。
它包含本地介质生成的 WinPE FAT，二进制不进入 Git。

这是此前用户允许的新私有 Linux boot 文件发布，不是分区刷写或 Android userdata
写入。没有替换 Android/Linux FIT、模块或设置文件；发布前后 android.itb、linux.itb、
xboot.state 的 SHA-256、大小与 inode 完全相同。

`boot_asset_store.py` 先检查真实 OP8、已验证 ext4 UUID/PARTUUID、目录 device/inode、
root 所有权及0700权限，再通过固定目录 FD 操作。仅接受带内容哈希的 windows-* 名字，
以 O_EXCL/O_NOFOLLOW 创建0600暂存文件，核对输入哈希并 fsync，完整读回后核对哈希。
通过不覆盖目标的 linkat 发布，再同步目录、删除本轮暂存名并再次同步目录。
任何既有目标（含符号链接）均拒绝；中断留下可检查的本轮暂存文件，不清理其他内容。

主机用例检查真实发布、重复目标拒绝、短输入、哈希不符、同步失败与符号链接目标；
手机本轮真实发布及读回已通过。凭据通过交互终端交给 SSH，不进入文件、Git、
环境变量或进程参数；复用已存在的 USB 地址与已有 SSH 主机密钥。

主机入口 `scripts/publish_boot_asset.py --help` 使用已认证 SSH master 和只读预检
得到的身份信息。它将代码与数据经 SSH 传入，不在手机安装脚本。
本地预检、发布结果、前后文件身份保留在忽略的
`artifacts/firmware-handoff-20261027-v1/linux-stage/`。

发布后已通过 Linux 正常同步／关机返回 fastboot，并在 RAM 候选中完成 X-Boot
大文件读取、SHA-256 校验及 UFS 停止。UEFI 随后完整读回载荷，用户确认 PASS、CRC 均为 EF37D8C2；手机 WinPE
尚未启动。见[大文件交接记录](LARGE-FIRMWARE-PAYLOAD-20261027.md)。

2026-10-28：新增 `windows-winpe-fat-1d8654d475e7fd16.img`，通过同一
新文件发布器写入并完整读回 SHA-256；原 WinPE 文件及 Android/Linux FIT
哈希仍匹配。该载荷在 wimboot FAT 中增加两份诊断脚本，原始 WIM 不变；
QEMU 已执行至设备枚举并返回提示符，实机尚待验证。Linux 收到正常重启
请求后约一分钟才重新启动并返回 Linux。随后一次带 `bootloader` 参数的正常
重启也等待约一分钟，最终自动进入 fastboot，无需按键。不能根据较早的历史
哈希声称启动选择状态文件在本轮保持不变。
