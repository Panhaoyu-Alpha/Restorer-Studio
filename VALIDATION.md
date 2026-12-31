# Restorer Studio 验证记录

## 0.1.0 版本调整与功能介绍

三端沿用上一版功能，软件名称统一为 Restorer Studio。版本字段、HTTP 服务标识和新导出的存档 ZIP 文件名使用 0.1.0。面向玩家的 [功能介绍](功能介绍.md) 同时放在本源码包和两套桌面包的启动程序旁。

Android 应用包名为 `io.litematica.restorer.studio.mobile`，versionCode 为 1301。由于本次构建没有上一版的签名私钥，使用了新签名和独立包名，可保留旧版应用。两者的登录和配对数据互相独立。新签名证书 SHA-256 为 `b8083e45068744c73de7d2905732a2a0a18f19423b3a69c5a4c0bf4c4b6b74f4`。

| 项目 | 实际验证范围 |
| --- | --- |
| Android | 从当前源代码重编应用、Agent、工作台与 Python 服务，复用经文件摘要验证的上一版四架构 Java 运行时及原生入口。APK v2/v3 签名、16 KiB 对齐、包名、版本和应用名通过校验。 |
| Android 启动 | 使用本次构建的 Activity 类和 APK 资源，在 API 26、30、35 的 Robolectric 框架下通过 24 项测试，覆盖主题、恢复、终端返回和授权框等。 |
| Android 集成 | 使用 APK 打包的 Python 服务和两个模拟游戏进程，验证配对、查询、执行、采集及退出。Chromium 测试通过备用浏览器恢复、示例打开、导出、采集页和模拟原生授权回调。 |
| Python | 77 项回归测试通过，包含登录复用、临时副本、Web 服务与发行包检查。 |
| Windows 和 Linux | 两平台各重编 x64 和 ARM64 共四套应用模块。通过 75 项打包回归及 8 组工作台测试，包括灯塔示例、编辑、导出和保护容器。Linux ARM64 使用 QEMU。Windows 在 Linux 上验证了兼容的 Python 字节码和文件架构。 |
| 范围限制 | 未在 Android 及 Windows 真机安装，未连接真实微软账户、游戏服务器或运行 Shizuku 和 Root 服务。下方为早期版本记录，与本次结果分开。 |

| 本次文件 | SHA-256 |
| --- | --- |
| Restorer-Studio-Android.apk | `6547dcad2651480b1719a34b5a4ded83eda950213560dca869cab4bd960303ef` |
| Restorer-Studio-Windows.zip | `decc3cc67d6af857eca22286232679fcdefdc232cd8f807ae23d7531d574264e` |
| Restorer-Studio-Linux.tar.gz | `4abb1a00895c62ac9f8672986ee59b2d6e9d8dc146f65d4d1a93c2a668aacb94` |
| 功能介绍.md | `b3a1d8f350656360584f45936dcb05ca0bd2350e1ef1e85bc08a03ed6c0f8fa3` |

## 历史记录 · 1.3.0 直接建造登录、终端和启动器采集

直接建造的首次登录在角色核对完成后保存。授权成功与实际建造的结果分开记录。连接失败、指令权限不足不会撤销已保存的登录，也不会自动重放建造指令。本机没有 30 分钟或其他定期失效设置。微软授权必须仍可使用或刷新。

### 本次验证

| 检查项 | 结果和边界 |
| --- | --- |
| 回环登录和建造 | 模拟控制台及本地游戏服务器覆盖直接建造、登录测试、角色更换、授权中止、拒绝建造、重启复用、旧任务并发写入、存储失败、规则确认和主动退出。模拟一年后无本地超时。 |
| 官方 ViaProxy 3.5.1 | 在隔离环境使用合成账号。首次直接建造按 26.1 核对角色并在进服前保存，重启后以 26.4.1 选择同一角色，未要求新设备码。没有使用真实微软账号或用户服务器。 |
| Android 安装包 | 四个 ABI，内部版本 1300，包名与 1200 版一致。APK 签名 v2、v3 和 16 KiB 对齐通过。签名证书 SHA-256 为 `ce43680bcce342eafae4091abd2a2a4a4548e5bcb6d355eac82ead46bbe12bba`。打包的 Python 服务和 Agent 通过双模拟 JVM 配对、进程识别、指令、物品、实体、投影导出和进程退出检查。 |
| 启动与终端 | 24 项 Robolectric 测试通过，覆盖 API 26、30、35。包括打开工作台、系统主题与保留设置、页面恢复、终端工具栏与返回键、系统文档地址、取消授权框。测试使用 APK 资源和编译后的 Activity 类，暂停原生终端进程和 Python 启动线程。 |
| 存档读取 | Java 测试 143 个断言通过。包含 FCL、ZL2 两类目录、独立游戏实例、三种维度、新旧存档格式、区域与外置区块文件、选区边界、读取中变化、取消、路径限制和传输中断。另有 7 项临时副本与本机服务测试。 |
| 采集界面 | 对签名 APK 的前端模拟原生回调，接入实际本机 HTTP 服务。检查拒绝授权、改选目录、文件路径识别、自动复制与剪贴板错误、选择世界、取消重试、导出数据与清理、切回已配对游戏。测试宽度 195 至 1100 CSS 像素。可给 `check_capture.py` 增加 `--screen preview.png` 生成模拟进程与示例世界的界面截图。 |
| 备用浏览器与编辑 | Chromium 和 Firefox 通过一次性链接、来源校验、过期、恢复、工作台共享、示例与下载检查。Chromium 另测换码、预览、导出与编辑，包含窄窗布局。 |
| 桌面 | Linux x64 和 QEMU ARM64 均启动实际程序并检查登录、拒绝建造后重启复用、服规开关、退出和导出。发行版模块测试 60 项通过。Windows 两个架构检查 PE、依赖和文件内容，并在 Linux 上用兼容 Python 执行打包字节码和导出。 |
| Python 测试 | 共 199 项，通过 197 项。因缺少指定的 JDK 17 与 1.20.1 游戏映射缓存跳过 2 项。独立的 JVM 动态附加集成模块不计入本轮，相关环境限制见下方历史记录。 |

### 仍需设备验证

- Android 真机安装与升级、系统手势、软键盘、Keystore、实际 Shizuku 或 Root 服务及 FCL 和 ZL2 的系统文档提供程序。未在带 Root 的设备上执行此次测试。
- Windows 原生启动和 DPAPI。真实微软账户授权续期、实际游戏服务端和手机厂商后台限制。
- Shizuku 或 Root 只用于在指定启动器的本地存档中查找和读取已保存区块。未保存数据和多人实时数据需要游戏端配对，访问范围由游戏和服务器权限决定。

### 发行文件摘要

| 文件 | SHA-256 |
| --- | --- |
| Restorer-Studio-Android.apk | `10439c37c413402c6e2b77e4a35ab0950e11ae43893409eaa1597cf6403f3024` |
| Restorer-Studio-Windows.zip | `3704925c1ab089c60ac202278ad3ceb7f3bdc5c7fa0002a7573d3a96511ef0dc` |
| Restorer-Studio-Linux.tar.gz | `1cedbdf70dc830ce5c4371b7324167b6d9cccd60686cf5d38c208367b14fc1b4` |

复测启动器读取可在仓库根目录运行下列命令。框架测试和打包界面测试命令见 [Android 工程说明](android/README.md#启动回归测试)。

```bash
python -m unittest tests.test_via_reuse tests.test_mobile_snapshot
out=$(mktemp -d)
javac --release 8 -encoding UTF-8 -d "$out" android/src/WorldReader.java android/src/WorldSnapshot.java android/tests/WorldReaderTest.java
java -Xmx64m -cp "$out" io.litematica.restorer.WorldReaderTest
```

## 1.2.0 登录保持与自动确认服规

Android、Windows 和 Linux 的内置 ViaProxy 会保存最近一次测试成功的角色。本机没有登录倒计时。微软设备码的输入窗口仍由授权服务控制。用户退出或重新测试会删除本机保存的角色。正式连接仍由 ViaProxy 检查并刷新微软授权。

| 检查范围 | 结果与边界 |
| --- | --- |
| 登录与重启 | 使用独立测试进程模拟 ViaProxy 控制台，搭配真实回环套接字和压缩游戏协议。测试登录后两次重启、换版本、角色名大小写变化均可复用。模拟一年后仍可恢复。核对角色不匹配、资料损坏、临时目录清理、意外断开、存储失败、手动退出、并发更新与取消。 |
| 官方 ViaProxy 3.5.1 | 在隔离环境运行校验过的 JAR 和合成账号，分别对 26.4.1 和 26.3 验证读取原生账号及选择角色，未请求新设备码。另分四个进程验证保存、恢复、退出和退出后重启。合成账号不能用于线上登录。 |
| 服务器规则 | 78 个版本的协议表均通过标准规则确认测试。26.1、26.4.1 的回环游戏服验证了压缩连接中的玩家指令和快捷栏放置。关闭自动确认时停止。重复、格式异常、转服、切换世界及取消均不会触发自动继续建造。 |
| Android APK | 与上次独立版包名、签名证书相同。versionCode 从 1103 升至 1200。四种 ABI、APK v2/v3 签名、16 KiB 对齐、APK 内 Python 服务和双模拟游戏进程的连接、执行、采集及退出检测通过。 |
| Android 界面和登录存储 | Robolectric 在 API 26、30、35 上共通过 15 项，包括主题、重建、恢复和 AES-GCM 加解密及损坏拒绝。加密测试用临时密钥。另在浏览器模拟原生接口，加载 APK 内网页及服务，在 12 种宽度下检查最长角色名和退出后重开。见[登录状态示例](android/tests/screens/verified.png)。 |
| 浏览器 | 使用 Chromium 和 Firefox 验证 APK 恢复入口、示例导入与下载。Chromium 验证换码、跨预览状态、新规则选项、免重复验证的建造和退出。导入后检查 195 至 1260 像素间的 28 种窗口宽度。 |
| 桌面 | Linux x64 与 QEMU ARM64 均启动打包的应用，测试四次跨进程登录、建造、退出、重启。另有 54 项发行模块回归。Windows 校验 x64 和 ARM64 的 PE 架构、依赖与 Python 字节码。两种归档均逐文件回读。 |
| Python 回归 | 不含单独的 JVM 集成模块，186 项中通过 184 项。两项因环境中缺少测试指定的 Windows JDK 17 及 1.20.1 游戏映射缓存而跳过。 |
| 独立 JVM 集成 | Java 21 预加载 Agent 通过。当前环境禁止绑定 Unix 域套接字，三项运行中 JVM 动态附加测试均无法打开 Attach 套接字。另跳过一项 Windows JDK 17 用例。ViaProxy 的玩家进服功能不依赖动态附加。 |
| 尚未实测 | 未使用真实微软账号或用户的目标服务器。没有实际测试微软授权长期续期、设备厂商的 Android Keystore、Windows 原生启动与 DPAPI，也未在用户手机上安装本版。 |

复测登录与规则的命令如下。

```bash
python -m unittest -v tests.test_via tests.test_via_reuse tests.test_player
python -m tests.player_ui
```

### 发行包 SHA-256

```text
761a2f64af48f45c3dab1a840bd6573e45361c72fb7a9e4dc091e316fc443897  Restorer-Studio-Android.apk
857b4b6d90a6885b6635be5e5bd516b63c63862a0309f52ddb2733722a6505f6  Restorer-Studio-Windows.zip
0c73bb9059eb5561ffbd359de5e6ec52ce37ee640df78a08afbce0972e77abc0  Restorer-Studio-Linux.tar.gz
```

## Android 1.1.3 历史验证

这次更新只涉及 Android 启动、名称与恢复。独立版的应用包名和签名证书保持不变，内部版本号为 1103。构建不包含用户账户、配对数据或签名密钥。

| 检查 | 结果 |
| --- | --- |
| 旧版回归 | 用旧版 Activity 与打包资源在 Android 11、15 的框架测试中复现深色启动空指针。窗口尚未挂载就读取系统栏控制器。 |
| 新版启动与重连 | 使用签名包的资源和同次构建的 Activity，在 Robolectric 的 Android 8、11、15 上跑四组主题组合，每组检查首次创建和重建。12 项均通过。模拟渲染器退出后，检查按钮有效面积、重连后的同一地址、认证头和 JS 桥。 |
| 模拟器 | 通过 Android 15 x86_64 软件模拟器安装更新并在深色模式冷启动。系统返回启动成功，本机工作台首次请求返回 HTTP 200。模拟器内置 WebView 124 的渲染进程随即异常退出。同一模拟器自带的 WebView 测试程序加载独立的简单 HTML 也在相同的原生库位置异常退出。应用保留了恢复入口，工作台通过本机浏览器打开。Android 11 的整机模拟器自身启动超时，只记录框架测试结果。 |
| 浏览器恢复 | 使用最终 APK 内的 Python 服务和网页资源，在 Chromium 和 Firefox 的 320 像素宽视口验证一次性入口，载入灯塔示例、导出函数文件并核对共享状态。重复使用、过期和不同来源的请求均会被拒绝。启动器配对、终端和目录选择需要原生桥接。 |
| Android 端到端 | 在 Android 15 的系统 WebView 退出后，点「在浏览器中打开」和「继续」。在飞行模式下，Firefox Focus 162 通过回环地址接入正在运行的应用。实际点击灯塔示例，导入、计算、工作台和预览接口都返回 200。页面显示 1,648 个待放置方块与 546 条优化后指令，底部五个入口完整可见。应用进程从启动到切换浏览器始终保留。 |
| 后端与打包 | 56 项服务、登录、下载和桥接测试通过。对比上次发布的 Android 包，验证包名、签名、升级版本和应用标签。四种 ABI 的资源、签名、Agent 和双启动器模拟 JVM 检查通过。 |
| 待实测 | 未在用户的真机验证 WebView、系统默认浏览器跳转、微软授权和真实游戏连接。 |

[恢复页截图](android/tests/screens/recovery.png) · [浏览器工作台截图](android/tests/screens/workbench.png) · [加载示例后](android/tests/screens/example.png)

重跑入口见 [Android 启动测试](android/README.md#启动回归测试)。下方保留上一版源码交付时的测试记录。

## 1.1.0 历史验证

本版基于 1.0.0 源码。交付物为源码与 Python 单文件工作台。Android 保留 Java 宿主、WebView 和本机 Python 服务。页面参照 Material Design 3 设计，未迁移到 Jetpack Compose。没有发布到外部仓库或运行云构建。

## 本次实测

| 范围 | 方法与结果 |
| --- | --- |
| 小窗溢出 | 用原 Android 资源拼装脚本和 WebKitGTK 加载 1.0.0 的工作台。360 CSS 像素窗口导入灯塔示例后，文档宽度为 410。1.1.0 下同一窗口和同一份 1,648 方块示例的文档宽度为 360。 |
| 自适应导航 | 用 1.1.0 的 Android 打包页面和模拟宿主接口，在 195 至 1260 CSS 像素间检查 28 个宽度，加入长文件名、展开的详情和设备码卡片。所有宽度下文档均未超出窗口。另测五个导航入口、系统返回的网页处理和模拟键盘缩放。 |
| 工作台端到端 | WebKitGTK 分别运行 Android 拼装页、手机浏览器版和桌面页。使用真实本机 HTTP 接口，替换外部 ViaProxy 进程，完成无服务器地址的角色测试、换码、返回刷新及结束。导入 9 × 9 投影与压缩存档，旋转 90°，定位到箱子。初次预览计划写入 45 格，开启保护后重新确认，实际写入 44 格、跳过 1 格。另用 Python 读回生成的区块，验证原物品记录保留。 |
| 授权状态 | 通过合成控制台输出、测试子进程、模拟时钟与错误响应，检查账号延迟出现、过期、拒绝、网络失败、角色不符、取消及换码。覆盖在第 307 秒收到角色结果的情形。没有向微软或真实游戏服发送登录请求。 |
| 大型存档 | 1 GiB 合成 Java 世界 ZIP 完成上传、预览、构建、下载和附加数据摘要校验。样本包含大体积保留文件，不能据此推算高密度世界的内存需求或手机耗时。 |
| Python 回归 | Linux、Python 3.12，除 JVM 集成模块外共 166 项。164 项通过，2 项因缺少 JDK 17 及 1.20.1 游戏映射缓存跳过。另有 Python 3.11 语法、JS 语法、Android XML 解析检查。 |
| 单文件版 | 无第三方 Python 包的隔离进程中实际启动桌面和手机布局，检查本机接口授权、静态文件、示例编辑、导出及存档分析。另测重复构建一致性、额外文件拒绝以及退出清理。 |
| 桌面 JVM | 在隔离副本中使用本机 JDK 21 编译器模块，指定 source 和 target 为 17。预加载 Agent 通过，Java 17 目标用例跳过。3 项动态附加因本环境 Unix 域套接字限制而超时，原版出现相同结果。交付物保留原始未配对 Agent。 |
| Android 宿主 | 检查清单、资源拼装、Python 桥接和登录生命周期。Java 仅在临时接口桩环境下检查。缺少完整 SDK 构建工具、NDK、JDK 25 与固定版本依赖，当前网络无法补齐。未生成 APK，未验证签名、实际 Android WebView、Termux 或真实账号。 |

## 复测入口

以下命令在源码根目录运行。完整测试需按 README 准备依赖。建议在独立副本里重编 Java Agent，避免替换现有归档。

```bash
python -m unittest -v tests.test_via tests.test_companions tests.test_auth_status tests.test_android_host
python -m unittest -v tests.test_impact tests.test_deploy tests.test_portable
python -m unittest -v $(find tests -name 'test_*.py' ! -name 'test_agent_jvm_integration.py' | sort)
python -m tests.large_world
```

大型世界测试建议预留 3.5 GiB 以上磁盘空间。另有可在 Chromium 中复用的脚本，需安装 Playwright 与 Chromium。工作流测试会替换 ViaProxy 进程并阻止玩家连接。当前环境使用 WebKitGTK 执行相同的页面工作流和单独的窗口尺寸检查，未运行 Chromium。

```bash
python -m tests.player_ui
python -m tests.player_ui --static android/cache/build/assets/studio/static
```

第二条需要先生成 Android 资源。手动构建步骤见 [Android 测试包](android/CI.md)。测试包使用临时签名，已安装的不同签名版本不能直接被覆盖。

## 真机验收

1. 在分屏和悬浮窗打开灯塔示例，滚动到备料清单，输入长文件名并切换横竖屏。确认最右侧「建造」可见可点击，弹出输入法时当前输入框仍可见。宽度和高度均满足条件时，应切换为侧栏。
2. 不加载投影，在「玩家进服」选择支持的正式版和 ViaProxy，填写本人的 Java 版角色名。点「只测试 ViaProxy 登录」，在微软页面确认后立即返回，等待角色核对。测试完成后临时代理应关闭。关闭、切换到旧码、断网及填写错误角色名时均不应进入游戏。
3. 另用自己的测试存档做小范围预演。在一处已有箱子的坐标对比普通覆盖和「只填空气」。切换策略或移动坐标后，确认勾选应失效。生成世界副本后用相同版本打开，检查箱子、物品、朝向和实体。
4. 登录问题复现时记录应用版本、Android 版本、页面所处阶段和已脱敏的错误文案。请勿提供设备码、验证链接、令牌、真实账号或密钥。

## 实现依据

- [Android 自适应导航](https://developer.android.com/develop/ui/compose/layouts/adaptive/build-adaptive-navigation)与[触控目标](https://developer.android.com/develop/ui/compose/accessibility/api-defaults)提供底栏、侧栏和最小触控范围的参考。此项目按 WebView 实际可用宽高切换，600 × 480 是项目阈值。CSS 像素与 Android 实机物理像素不能直接等同。
- [WindowInsets.Type](https://developer.android.com/reference/android/view/WindowInsets.Type)与[前台服务类型](https://developer.android.com/develop/background-work/services/fgs/service-types)用于核对宿主窗口和短时数据同步的适用范围。
- [微软设备码授权流程](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code)区分待确认、拒绝、代码错误及到期。浏览器页面结束后，仍需等待应用取得 Xbox 与 Java 角色结果。
- [ViaProxy 3.5.1](https://github.com/ViaVersion/ViaProxy/releases/tag/v3.5.1)为本项目固定组件。[MinecraftAuth 设备码示例](https://github.com/RaphiMC/MinecraftAuth/blob/main/README.md)给出默认等待时间。界面使用 5 分钟建议时间，额外 90 秒只用于接收已有结果，不延长服务端设备码寿命。原版将多种失败汇总为同一句提示，单凭截图无法诊断当次授权中断的唯一原因。
