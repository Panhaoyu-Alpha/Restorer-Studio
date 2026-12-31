# Restorer Studio · Universal 发行与构建

三个平台的发行文件均包含所需的 Python 和 Java 运行时。内部版本为 0.1.0，应用名称为 Restorer Studio。其他安装方式见 [README](README.md#安装)。

## 运行

| 系统 | 发行文件 | 包内架构 | 启动方式 |
|---|---|---|---|
| Android 8.0+ | `Restorer-Studio-Android.apk` | arm64-v8a、armeabi-v7a、x86_64、x86 | 按签名要求安装，打开 Restorer Studio。 |
| Windows | `Restorer-Studio-Windows.zip` | x64、ARM64 | 完整解压后进入 windows 目录运行 Restorer.exe，备用入口为 start.cmd。 |
| Linux glibc | `Restorer-Studio-Linux.tar.gz` | x86_64、aarch64 | 解压后在 linux 目录执行 `./Restorer`，如需手动打开浏览器，使用终端显示的本机地址。 |

桌面端按处理器自动选择 Python、原生扩展和 Java 25。Windows 根目录的选择程序为 x86 兼容程序，选择后的 Python、Java 和依赖均为原生 64 位。Linux 需 glibc 2.28 或以上。MCC 自动下载仅配置 x64。Android 32 位 x86 的内嵌 Java 为 21，其他三种架构为 25。Android 应用 ID 为 io.litematica.restorer.studio.mobile。覆盖旧包需使用同一签名证书。其他包名的旧应用的配对和设置不会迁移。请用新应用重新导出配对 JAR 并替换旧参数，避免两个 Agent 同时启动。免启动建造不需要配对。

Android 的单人存档采集支持 Shizuku、Root 及系统目录选择器。首次实时采集使用启动器专用配对文件。终端顶部可以直接返回原工作台。[Android 采集说明](android/README.md#从-fcl-或-zl2-采集)

## AI 设计

1. 先核对服务商域名，输入 Chat Completions 兼容接口的基础地址和 API Key。支持以 /chat/completions 或 /models 结尾的地址。本机免密模型可用 http://127.0.0.1:端口/v1。
2. 默认启用自动拉取。填好密钥后离开输入框即可选模型，也可点「刷新列表」。只向配置的服务请求模型 ID，不下载模型权重。返回的模型可能包含不支持对话的类型，请选择能按要求输出 JSON 的模型。列表失败时仍可手填。更换地址会清空密钥，提交生成或返修后也会清空。
3. 选 Java 版本后生成，检查方案中的版本和用料。载入编辑器后按预览时的 DataVersion 创建投影。版本、地形和权限仍需在写入前核对。

## 版本与快照

- 启动时检查 Mojang 清单，手动刷新可重试。新增条目与 misode/mcmeta 的 ID、类型及清单哈希匹配后才启用。离线时使用内置和缓存的版本。版本清单与模型服务独立。
- 免启动建造 → 玩家进服 → 快照版，直接显示可选的开发快照和特别版。预发布版与候选版在「预发布 / RC」。AI 和采集页面的「最新快照」选最近可用的开发快照。预发布、候选版本和特别版可从列表选择。手选后刷新不会替换该版本。导入存档 ZIP 后按存档版本锁定。手动选择精确版本可避免误用新方块。
- 内置 78 个 Java 版本，从 26.1-snapshot-1 到 26.4.1。7 个正式版和 71 个快照类版本各有对应的网络包和普通方块编号。玩家进服支持项目 Client ID 正版直连和获授权的离线私服。ViaProxy 3.5.1 和 MCC 仅用于已兼容的正式版。未随包附带已获批的项目 Client ID。
- AI 根据版本加入适用的建筑材料。对未来已同步的版本，生成时会尝试获取该版本的原版方块名，仅扩展常用装饰材料类别。获取失败仍可使用基础材料。新协议没有相符的网络包表时会标记待适配，不按相邻版发包。AI、存档和 RCON 的版本支持不代表游戏进程采集 Agent 已适配新接口。
- 测试时先用已备份的小范围世界。除存档副本外，已提交的操作不会自动撤回。

## 微软授权

进入「玩家进服」填写 Java 版角色名，建造时可直接按预览确认并登录。也可点「只测试 ViaProxy 登录」，单独测试不连接游戏服务器。需要验证时，ViaProxy 会显示本次授权入口和短码。点「去微软验证」即可打开对应页面。页面没有自动填入时用「复制代码」。自动复制默认关闭，打开后仅在本次工作台中生效，每个新码自动复制一次。剪贴板权限被拒绝时可以长按选择。复制内容可能由系统同步，请勿转发。

若页面报代码无效，关闭旧页，在原任务点击「重新取码」并等待新的卡片。重新取码会关闭旧的本机登录进程，不会重复建造。微软页面成功后回到工作台等待角色核对。卡片时间仅供参考，验证服务和组件可能提前结束该次登录。已结束的任务需重新预览并确认。只在自己的设备上核实授权，确认应用名称与角色一致。

直接建造和登录测试都支持保存登录。三端内置模式长期保存最近一位通过核对的角色，重启后自动恢复。建造时在进服前保存，连接中断或无建造权限不会清除这份登录。角色名不区分大小写，可更换服务器或已适配的正式版。点击「退出登录」、重新测试或清除应用数据会移除原登录。若上游授权被拒绝或令牌无法刷新，需重新登录。外接 Termux 配对不共享本机登录。

Android 使用 Android Keystore 管理密钥并以 AES-GCM 加密资料。Windows 使用当前用户的 DPAPI 保护资料。Linux 在权限为 `0700` 的私有目录中保存权限为 `0600` 的原生账号文件，文件内容未经额外加密。每次代理运行使用独立临时目录，正常结束时清理。详见[登录资料如何保存](PLAYER.md#登录资料如何保存)。

## 连接与确认

ViaProxy、正版直连和获授权的离线私服默认勾选「自动确认服务器规则」。请先阅读服规，决定是否启用，再核对预览并手动确认建造。修改选项需要重新预览。仅自动响应配置阶段的原版 `code_of_conduct`，遇到转服、切换世界或交互窗口仍会停止。MCC 自行处理连接。详见[玩家进服说明](PLAYER.md)。

## 验证与边界

- 已对 78 个版本进行本地模拟进服、玩家指令及快捷栏放置测试。快照表源自相应原版服务端注册表，不包含游戏代码。不能替代多人服务器实测。
- 各平台的构建检查、模拟测试和未验证项见源码中的[验证记录](VALIDATION.md)。
- 1.1.0 的测试环境无法创建 Unix 域套接字，Linux 动态附加到 JVM 的三项测试超时。预加载 Agent 的测试通过。若桌面游戏不接受动态附加，使用工作台提供的启动参数预加载 Agent 后重启游戏。免启动流程不依赖这项功能。

## 源码构建

构建器输出文件名包含内部版本号，发布时使用上表中的文件名。

| 平台 | 构建器输出 |
|---|---|
| Android | `Restorer-0.1.0-Universal.apk` |
| Windows | `Restorer-0.1.0-Windows-Universal.zip` |
| Linux | `Restorer-0.1.0-Linux-Universal.tar.gz` |

桌面版在 Linux 上使用 Python 3.12、Zig 0.13、curl、tar、zip。执行 `python scripts/build_universal.py ../release --pack`。工具按 scripts/universal.json 校验所需文件，默认使用固定版本的主机 JDK，也可传入 `--jdk` 和 `--zig`。在源码目录执行 `python scripts/verify_universal.py ../release/windows ../release/linux`。Android 完整构建见 android/README.md。可选环境变量 RESTORER_FIX1_RUNTIME_APK 仅接受匹配摘要的 Beta 3 fix1 Universal 原包，复用时将 AndroidX 注解依赖按 android/runtime.json 放在 RESTORER_RUNTIME 下的 ax.jar。请使用自己的签名密钥。请勿把凭据、密钥或构建缓存放进源码包。

快照表可用 Java 25 对对应版本的原版类路径运行 java-agent/tests/ProtocolList.java，按 scripts/snapshot_tables.py 文件头要求放置输出，再执行该脚本。普通用户不必生成协议表。
