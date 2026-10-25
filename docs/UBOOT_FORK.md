# X-Boot 的 U-Boot 衍生分支

X-Boot 可以像 MariaDB/MySQL 那样拥有自己的源码分支、提交和发布节奏，同时继续
吸收上游修复。当前已建立本地 `forks/u-boot` 的 `xboot/main` 分支，基于
U-Boot v2026.01 / `127a42c7257a6ffbbd1575ed1cbaa8f5408a44b3`。
没有替换 XBL/ABL，也没有因此改变手机的启动入口。

## 本次整理的内容

三个集成提交覆盖当前 X-Boot 工作树的引导管理器、菜单、会话设置、诊断、
OP8 runtime 导入、USB、按键和 Qualcomm 适配，以及独立构建配置。
源文件可在该分支中直接编辑和提交；构建无需再运行根项目的字符串补丁注入。
原 U-Boot 源码、版权与各文件许可证保留，Noto 字体许可一起带入。
新增代码继续沿用已有 SPDX 标注；参见衍生树的 `Licenses/README` 与 `XBOOT.md`。

本次是工作树快照，包含尚未部署的 fastboot/recovery 修复候选和 RAM 设置，
不能把整个分支标成已真机验证。底层 UFS 驱动存在，但设置持久化仍需实现与验证。
fastboot 的 UFS 刷写后端是另外一件事。

上游缓存是浅克隆，当前保留上游基点和三个衍生提交；不是完整的历史镜像。
`upstream` remote 指向官方仓库，后续确有需要时可补全历史。
本轮没有创建远端仓库、推送或发布版本。

## 独立构建

以下命令只编译主机上的 ARM64 目标；用新的输出路径，不打包或部署 boot 镜像：

```sh
python3 scripts/build.py op8 --source forks/u-boot --output artifacts/my-fork-build
```

或者在衍生树中直接用 U-Boot 的构建方式：

```sh
make -C forks/u-boot O=/absolute/path/inside/X-Boot/to/new-output CROSS_COMPILE=aarch64-linux-gnu- xboot_op8_defconfig
make -C forks/u-boot O=/absolute/path/inside/X-Boot/to/new-output CROSS_COMPILE=aarch64-linux-gnu- -j8
```

`xboot_qemu_defconfig` 是分开的测试目标配置；它只在被选择时启用
`CONFIG_XBOOT_QEMU_TEST`。创建这个配置、配置构建或编译，都不会启动 QEMU。
本次没有运行模拟器，OP8 配置没有启用 QEMU 测试模式。

OP8 部署仍然需要匹配的外层 boot 容器、控制 DT、Android/Linux FIT 和源槽位。
直接编译出的 `u-boot.bin` 不能据此认定已经可独立刷入并运行。本轮不执行部署步骤。

## 如何保存和恢复衍生源码

本地衍生 checkout 放在忽略目录 `forks/`，完整源码来自固定上游。
可纳入根仓库版本管理的差异保存在 `patches/u-boot/`：三个 Git 补丁、`series`、
上游来源、快照提交/tree 与补丁 SHA-256。包含当前未提交功能的完整源代码差异。

在新的目录恢复，保留原衍生树：

```sh
python3 scripts/uboot_fork.py restore --output forks/u-boot-restored
```

恢复过程核对固定上游与补丁哈希，通过 `git am` 重放提交，并核对最终 Git tree。
目录已存在时拒绝覆盖。它不接触手机，也不打包镜像。

首次建立或导出新的根工作树快照，可指定两个新的目录：

```sh
python3 scripts/uboot_fork.py snapshot --output forks/u-boot-next --patch-dir patches/u-boot-next
```

这条命令捕获的是根项目的集成工作树。以后直接在衍生分支做的修改，应在该分支中
提交，再从它导出更新后的补丁序列；不要把根 `src/` 和衍生树当作两套独立的功能
源码同时维护。现有默认构建路径仍保留，以免打断正在进行的 Android 工作；
使用 `--source` 时直接构建衍生树，不覆盖它或调用注入流程。

## 长期维护建议

- U-Boot 核心、通用设备模型和大部分驱动继续跟随上游；X-Boot 管理菜单、设置、
  多系统启动策略与设备适配。OP8 是首个目标，其他设备复用同一管理器。
- 保留 `xboot/main` 开发分支与稳定发布标签，版本可表示为
  `X-Boot 0.1 / U-Boot 2026.01`，明确项目版本与底座版本。
- 升级上游先在测试分支 merge/rebase，并逐项检查本地下游改动；不自动升级手机。
  上游维护流程可参考 [U-Boot Development Process](https://docs.u-boot.org/en/latest/develop/process.html)。
- 字段有限、双副本的持久化设置适合做成 X-Boot 模块；不需要先大幅改动 U-Boot 核心。
- 根项目保留打包、预览和检查工具。以后确定发布托管位置后，核心衍生仓库可独立
  发布，根项目锁定其提交；本轮尚未进行远端发布或改变现有部署产物。

本轮检查结果与日志位于 `artifacts/fork-review-69hdn595/`。

验证结果：独立 `make` 与根构建工具 `--source` 两种 OP8 构建均通过；
69 项主机测试通过；四个 X-Boot C 模块的 GCC 静态分析通过。
补丁重放后的 Git tree 与原快照完全一致，两个衍生 checkout 均为干净工作树。
只编译了 OP8 目标；没有运行 QEMU、访问手机或打包 Android boot 镜像。
