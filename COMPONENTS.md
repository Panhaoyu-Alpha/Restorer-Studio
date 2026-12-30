# Restorer 1.0.0 Universal · 组件

Android versionCode 1000。桌面版使用 Temurin 25.0.5.1+2 的 Java 模块，Windows ARM64 用 Zulu 25.38.201。各架构单独链接，分发目录含各模块的 legal 文件。Linux 用 Astral python-build-standalone CPython 3.12.16，Windows 使用 CPython 3.12.10 嵌入包。psutil 7.2.2，cryptography、cffi 和 pycparser 使用各目标架构的预编译 wheel。完整来源、校验值及版本见 scripts/universal.json。源码可从 [Temurin 25](https://github.com/adoptium/temurin25-binaries/releases)、[Azul](https://www.azul.com/downloads/?package=jdk#zulu)、[OpenJDK](https://github.com/openjdk/jdk25u) 和 [CPython](https://github.com/python/cpython) 获取。

本次 Android 构建复用 0.5.1 Beta3 fix1 的四套 Java 运行时与两类原生入口，校验旧 APK 摘要和运行时清单，重编工作台、DEX、Java Agent 核心并重新签名。游戏专用采集扩展沿用源码包所附版本。保留 Termux 和独立组件的许可证。未打包账户、签名密钥、ViaProxy、MCC 或游戏程序。

## 旧版来源记录

2026-12-27。应用版本为 0.5.1，Android versionCode 505。此测试版不包含游戏本体、用户密钥或第三方建筑素材。

- Windows x64 使用 Eclipse Temurin 25.0.6+6 EA，Linux x64 为 25.0.6+7 EA。上游 [Temurin 25 二进制和对应源代码](https://github.com/adoptium/temurin25-binaries/releases)，许可证见 java25/legal，Java 源码也见 JDK 的 lib/src.zip。构建清单 scripts/jdks.json。
- Android 嵌入 [Termux v0.119.0-beta.3](https://github.com/termux/termux-app/tree/v0.119.0-beta.3) 的 terminal-emulator、terminal-view 与 JNI 伪终端。源码版含使用的源文件及许可证。修改日期 2026-12-27，TerminalSession 使用 ParcelFileDescriptor 管理 PTY，新增本机终端、启动进程、状态入口和构建脚本。安卓整合程序按 GPL-3.0-only 分发，保留各独立依赖的许可和版权，见 android/termux/COPYING、LICENSE.md 及 APK 的 assets/jre。上游 ZIP SHA-256 为 1fc1f102fb2a95fb3b924a29359f7344b8adc11ea60795102497246432858b2a。
- Android JDK 使用 [Termux Packages](https://github.com/termux/termux-packages) 的 OpenJDK 25.0.5.1 与 21.0.13.1 组件和本地库。来源、版本与 SHA-256 见 android/runtime.json。jlink 保留 Java legal，精简无头模式不需要的音频、X11 和字体依赖。AndroidX annotation 1.3.0 采用 Apache 2.0。应用终端使用 /system/bin/sh，无 root 要求。Chaquopy、Python 许可随 APK 提供。
- [ViaProxy 3.5.1](https://github.com/ViaVersion/ViaProxy/releases/tag/v3.5.1) 与 [MCC 2.0 EA13](https://github.com/MCCTeam/Minecraft-Console-Client/releases/tag/v2.0.0-early-access.13) 为独立的可选程序。按所选方式首次使用时下载并校验。授权由这些应用自行处理，Restorer 不提供第三方应用密钥。MCC 519 仅保留旧脚本协议。
- 建筑设计参考 [PixelBuilder](https://github.com/zpp520-freeman/pixelbuilder-building-design)、[Archivox](https://github.com/ariamather/Archivox) 和用户提供的造境工坊 1.3「声望」提示词版（原作者署名渣屁屁）。本项目独立编写几何格式、模型提示、检查和样例。没有复制这些项目的脚本、素材库或提示词包，不需要安装它们。
