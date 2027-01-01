# Restorer Studio 验证记录

## Material 3 工作台与施工手册分支

基于主分支 `516256c` 开发。本文下方保留旧版本验证记录。当前分支的 [26 项功能与使用限制](FIELDBOOK.md) 适用于本次测试构建。

| 项目 | 本次结果 |
| --- | --- |
| 应用身份 | 与基线逐字节比对 AndroidManifest.xml，并从最终 APK 用 aapt2 复核。包名 `io.litematica.restorer.studio.mobile`，应用名 `Restorer Studio`，版本 0.1.0（1301）。 |
| 安装包 | 当前源码打包，四架构运行时、APK v2/v3 签名、16 KiB 对齐、包内资源及 CRC 检查通过。使用独立的临时证书，与下方历史证书不同。 |
| 启动与恢复 | Android API 26、30、35 下的 24 项 Robolectric 测试通过。Chromium 中验证一次性浏览器入口、导出以及工作台共享。 |
| 游戏采集 | 两个模拟 JVM 完成配对、查询、执行、物品与实体采集、退出检测。启动器世界读取通过 143 项检查。原生授权和文件选择采用模拟回调。 |
| 新增后端测试 | 8 项通过。覆盖九种造型和撤销、负坐标区块、选区与纯方块导出、计划过期、编辑差异，以及 26,000 格图纸抽样时的完整计数。 |
| 界面 | Chromium 加载桌面和 APK 内界面。测试灯塔示例、切层、选区书签、查找定位、库存与采购、登录状态和存档副本。五个 Android 页面的宽度检查覆盖 195 至 1100 像素，手册弹层覆盖 240 至 760 像素。 |

测试包 `Restorer-Studio-Android-test.apk` 的 SHA-256 为 `b9a6e61b17bb1f736d56a1ef2b21cc680c14a10fef499b2e147a6a235ca59da5`。测试证书 SHA-256 为 `9f055fc209f115e43896982a3fd0f1b75e05c2839369fcf7bf54e945789b373b`。后续重新构建的测试证书和安装包摘要可能不同。

**验证边界**　未在 Android 真机上运行 JNI 初始化、登录微软账户、授权 Shizuku 或 Root，也未连接真实游戏服务器。模拟启动通过不能排除特定设备的启动故障。

完整 unittest 回归共 216 项，210 项通过、3 项跳过、3 项报错。跳过项需要 JDK 17 或本地 1.20.1 映射缓存。报错项为桌面端命名空间附加与重新附加、中间命名空间附加、实时方块读取，均在连接模拟目标 JVM 时出现 AttachNotSupportedException。未修改的基线在同一环境中也复现了这三项错误。Android 启动器的预加载配对路径单独验证通过。

## 0.1.0 版本调整与功能介绍

三端功能统一，软件名称统一为 Restorer Studio。版本字段和 HTTP 服务标识与源码版本一致。当前源码导出的存档文件统一为 Restorer-world.zip。面向玩家的 [功能介绍](功能介绍.md) 同时放在本源码包和两套桌面包的启动程序旁。

Android 应用包名为 `io.litematica.restorer.studio.mobile`，versionCode 为 1301。由于本次构建没有上一版的签名私钥，使用了新签名和独立包名，可保留旧版应用。两者的登录和配对数据互相独立。新签名证书 SHA-256 为 `b8083e45068744c73de7d2905732a2a0a18f19423b3a69c5a4c0bf4c4b6b74f4`。

| 项目 | 实际验证范围 |
| --- | --- |
| Android | 从当前源代码重编应用、Agent、工作台与 Python 服务，复用经文件摘要验证的上一版四架构 Java 运行时及原生入口。APK v2/v3 签名、16 KiB 对齐、包名、版本和应用名通过校验。 |
| Android 启动 | 使用本次构建的 Activity 类和 APK 资源，在 API 26、30、35 的 Robolectric 框架下通过 24 项测试，覆盖主题、恢复、终端返回和授权框等。 |
| Android 集成 | 使用 APK 打包的 Python 服务和两个模拟游戏进程，验证配对、查询、执行、采集及退出。Chromium 测试通过备用浏览器恢复、示例打开、导出、采集页和模拟原生授权回调。 |
| Python | 77 项回归测试通过，包含登录复用、临时副本、Web 服务与发行包检查。 |
| Windows 和 Linux | 两平台各重编 x64 和 ARM64 共四套应用模块。通过 75 项打包回归及 8 组工作台测试，包括灯塔示例、编辑、导出和保护容器。Linux ARM64 使用 QEMU。Windows 在 Linux 上验证了兼容的 Python 字节码和文件架构。 |
| 范围限制 | 未在 Android 及 Windows 真机安装，未连接真实微软账户、游戏服务器或运行 Shizuku 和 Root 服务。 |

| 首次 0.1.0 交付文件（历史快照） | SHA-256 |
| --- | --- |
| Restorer-Studio-Android.apk | `6547dcad2651480b1719a34b5a4ded83eda950213560dca869cab4bd960303ef` |
| Restorer-Studio-Windows.zip | `decc3cc67d6af857eca22286232679fcdefdc232cd8f807ae23d7531d574264e` |
| Restorer-Studio-Linux.tar.gz | `4abb1a00895c62ac9f8672986ee59b2d6e9d8dc146f65d4d1a93c2a668aacb94` |
| 功能介绍.md | `b3a1d8f350656360584f45936dcb05ca0bd2350e1ef1e85bc08a03ed6c0f8fa3` |

## 三端自动构建检查

GitHub Actions 已通过版本预检及 Windows/Linux 双架构构建和包体检查。Android 宿主及登录回归、世界读取检查通过，正式 APK 阶段因未配置发布签名而停止；没有自动公开不完整的 Release。原 APK 的证书 SHA-256 见上文。

## 源码清理

已移除被三端 Universal 构建取代的旧单架构 Windows 打包、PyInstaller 入口和旧 JDK 清单；Android 完整从固定依赖重新构建，不再允许复用旧安装包中的运行时。第三方依赖版本、存档格式和现有配对协议保持不变。
