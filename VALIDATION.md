# Restorer Studio 验证记录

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
