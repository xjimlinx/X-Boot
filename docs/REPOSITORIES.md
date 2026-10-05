# OnePlus8 工作区概览

本记录来自 2026-10-02 对本地目录、README、配置和启动脚本的只读检查。
顶层目录并非全部是独立 Git 仓库；没有逐项审计 AOSP 的上千个子项目。
没有查询手机，历史设备状态不能当作当前设备状态。
用户已明确确认 MainlineLinux 与 AOSP 都能运行；后续仅把它们作为只读参考。
以下 X-Boot 适配限制描述的是新的二级引导路径，并不否定现有系统的可运行状态。

| 目录 | 用途 | 对 X-Boot 的作用 |
| --- | --- | --- |
| `AOSP-OP8` | `repo` 管理的 AOSP Android 17 构建树；含 framework、应用、设备配置、vendor 和 4.19 下游内核；`op8-port` 保存适配与诊断工具 | 核对 instantnoodle/SM8250、boot header v2、4096 页面、96 MiB boot 容量、命令行与 Android 启动边界；不执行其中设备脚本 |
| `XeinOS` | 独立源码与复现 Git 仓库；October Zwei 品牌、固定 manifest、overlay、定制补丁和 release 记录 | Android OS 身份与已有定制的来源；X-Boot 是独立引导品牌 |
| `MainlineLinux-OP8` | Arch Linux ARM / Plasma 的主线移植工程，保存 OP8 Linux 7.2.5、专用 DTS、initramfs、模块与构建工具 | 复用已保存的 OP8 Linux 内核/DTB 和 initramfs 工具；只在 X-Boot 副本里替换 `/init` |
| `Harmony-OP8` | 当前为空 | 未来 OS 位置；本原型没有 Harmony 入口 |
| `X-Boot` | 原先为空，本轮建立独立引导项目 | U-Boot 集成、菜单、启动包、离线验证和文档 |
| `Boot-Anime` | XeinOS October Zwei 动画素材、参考图和产物 | Android 启动动画位于 OS 阶段；未导入固件菜单 |
| `XeinOS-work` | 导出检查点、源码状态和验证结果的工作目录 | 历史工作记录，不作为正式源码基线 |
| `aosp-baselines` | Android 镜像与输入检查点，包含基本功能、服务和品牌版本快照 | 从 `20261001-services-v3/images/boot.img` 只读提取已保存的启动负载，固定 SHA-256 |
| `device-work` | 按设备与日期组织的诊断工作区；分区备份、F74 DT/DTBO、日志、恢复实验 | 只读核对历史 `dtb_idx=6`、`dtbo_idx=17` 和 F74 DTBO，不运行刷机/恢复脚本 |
| `stock-extracts` | 2026-09-30 原厂 F74 系统文件与提取清单；README 明确说明不是完整 ROM/分区备份 | 说明 vendor blob 来源，本轮未导入 |
| `xein-pilot-state` | Xein Pilot 本地服务账号状态与测试资料 | 与引导无关；没有读取账号数据库 |
| `.migration-backups` | 目录迁移备份 | 与本轮构建无关；未展开或修改 |

Android 主线构建与下游内核移植是两条链：不能把 OP8 主线 Linux DTB 交给 Android
4.19 内核，也不能把 OP8 Pro (`instantnoodlep`) 或 8T (`kebab`) 的设备树当成 OP8。
X-Boot 为每个 OS 保存独立设备树，控制 DTB 只用于引导器自身。

`MainlineLinux-OP8` 中 9 月的 A 槽 Linux 记录与 Android 中 10 月的固化记录属于
不同时间的历史证据。本轮不据此推断手机仍有 Linux 根分区，也不推断 B 槽已准备好。
