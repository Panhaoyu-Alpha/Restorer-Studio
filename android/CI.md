# 手动构建 Android 测试包

仓库默认分支包含 `.github/workflows/android.yml` 后，有写入权限的成员可以在 GitHub 的 **Actions → Android · Test APK → Run workflow** 选择可信分支并启动。普通提交和拉取请求不会触发构建。流程只请求仓库内容读取权限，无需填写密钥。

通过检查后，在本次运行的 **Artifacts** 下载 `Restorer-Studio-0.2.0-debug` 并解压。产物只含 APK，保留 3 天。可使用检查步骤末尾的 SHA-256 核对文件。

**每次都使用新的临时签名。** 同包名下，Android 会拒绝用不同证书覆盖已安装版本。建议在单独的测试设备上安装。卸载旧应用会清除其私有数据及启动器配对，先导出项目并妥善备份。需要持续升级时，按 [Android 构建说明](README.md) 在本地保管并使用固定签名。

## 构建与验证范围

- Ubuntu 24.04 x86_64 使用 Python 3.11.14、Temurin 21 和 25、NDK r27d。构建器按 `dependencies.json` 和 `runtime.json` 检查依赖摘要。使用前请确认已阅读并接受所需 SDK 与各组件的许可。
- 先跑登录状态与 Android 桥接测试，再从源码生成四架构通用 APK。构建器检查签名与打包内容，`android/check.py` 从 APK 加载 Python 代码和 Agent，用模拟游戏 JVM 验证双路配对。启动测试使用签名包的资源和打包前的 Activity 类，在 Android 8、11、15 的 Robolectric 环境中检查系统主题、保存的主题覆盖、窗口重建和 WebView 挂载。这个测试暂停 JNI 后台任务。Playwright 使用从本次签名包解出的界面。浏览器恢复测试加载签名包中的 Python 服务，检查短期链接只能使用一次、过期和跨来源请求会被拒绝、浏览器导出以及工作台状态共享。仍需真机验证系统小窗、键盘、微软登录和实际游戏连接。
- 启动器测试使用本地世界夹具检查选区读取和副本校验。Android 框架测试检查返回键、授权窗取消及文件路径识别。采集页测试以模拟的原生回调连接到真实本机服务。Shizuku、Root、输入法和启动器的实际交互需要真机验证。
- 若日志提示依赖下载失败或摘要不同，检查上游地址及版本。Termux 使用滚动仓库，旧版软件包可能被移除。可在本地构建时将可信、摘要匹配的文件放入 `RESTORER_RUNTIME` 或 `ANDROID_CACHE`。不要跳过校验。每次签名和打包时间不同，各次 APK 摘要会变化。

参考 [GitHub 手动触发](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)、[多 JDK 配置](https://github.com/actions/setup-java#multiple-jdks-and-maven-toolchains)、[NDK r27d](https://github.com/android/ndk/releases/tag/r27d)、[Playwright CI](https://playwright.dev/python/docs/ci)。

## 正式发行

三端发布和长期证书配置见 [RELEASE.md](../RELEASE.md)。测试工作流仍使用临时证书，不会公开发布。

## 施工手册回归

本分支可在仓库根目录执行下列补充测试。设置 `CHROMIUM` 可指定本机 Chromium。最后两条命令从当前 APK 提取页面，运行时连接当前源码的本机服务，使用模拟 Android 桥接。

```bash
python -m unittest -v tests.test_fieldbook
python -m tests.fieldbook_ui
apk="${ANDROID_CACHE:-android/cache}/Restorer-$(python scripts/release_version.py)-Universal.apk"
tmp=$(mktemp -d)
unzip -q "$apk" 'assets/studio/static/*' -d "$tmp"
python -m tests.fieldbook_ui --static "$tmp/assets/studio/static"
```
