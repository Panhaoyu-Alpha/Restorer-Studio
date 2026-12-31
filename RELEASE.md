# Restorer Studio 三端自动发布

## 1. 正式签名（只需配置一次）

使用 **已发布的同包名 Android APK 的原签名密钥**，不要为了运行 CI 随意生成新密钥。若原密钥确已丢失，不能恢复旧 APK 的覆盖安装能力；需先确定新的签名基线及迁移方式，再继续发布。

进入仓库 Settings → Secrets and variables → Actions。一共需要：

| 类型 | 名称 | 值 |
|---|---|---|
| Repository secret | `RESTORER_SIGNING_KEY_B64` | 现有 PKCS12 签名库的 Base64 单行编码 |
| Repository secret | `RESTORER_SIGNING_PASSWORD` | 签名库密码 |
| Repository variable | `RESTORER_SIGNING_CERT_SHA256` | 现有官方 APK 的证书 SHA-256，64 位十六进制，不含冒号 |

当前 0.1.0 原交付 APK 的证书 SHA-256 已记录在 [VALIDATION.md](VALIDATION.md)，可作为现有签名基线核验。可在 Android SDK 的 build-tools 中运行 `apksigner verify --print-certs 已发布的.apk` 查看证书摘要。密钥与密码须通过 GitHub Secrets 提交，禁止放进提交、源码 ZIP、日志或聊天消息。另在个人安全存储中保留加密备份。不要删除原密钥。

正式构建会检查密钥存在且匹配指定证书，失败时不会退回临时签名。手动验证不读正式签名，仍使用每次生成的测试证书；不要用测试包覆盖正式版。

## 2. 验证后发布

1. 修改 `restorer/__init__.py` 的 `__version__`、`android/AndroidManifest.xml` 的 `versionName`，并提高 Android 的 `versionCode`（即使显示版本号重置，内部版本号也必须单调递增）。
2. 提交到 `main`。先在 GitHub Actions → Restorer Studio · Three-platform release → Run workflow 手动验证。本流程从同一提交生成 Android APK、Windows 与 Linux 双架构发行包、源码 ZIP 和 SHA256SUMS；手动运行只生成七天有效的测试产物，不会发布。
3. 确认测试通过且已配置正式签名，再推送与源代码一致的版本标签：

   ```sh
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

标签构建只接受来自 main 历史的稳定版标签，且版本与源码及 Android manifest 一致。通过构建及检查后创建 Release 草稿，核对全部五个附件的文件名、大小及校验和，再公开发布。已有同名 Release 时停止，不覆盖。若上传中断留下未发布草稿，先检查草稿中的附件，不要移动原标签。

建议限制 main 和 v* 标签的写入权限。代码中的签名指纹校验是防止意外换签的护栏，不能替代保护仓库和签名密钥。

## 3. 验证范围

自动化包含宿主与登录回归、Android 签名和包内资源、模拟游戏进程、浏览器界面及桌面双架构二进制校验。真机登录、Shizuku/Root、Android 升级以及 Windows 实机行为仍需要物理设备验证。详细构建方式见 [UNIVERSAL.md](UNIVERSAL.md) 和 [android/CI.md](android/CI.md)。
