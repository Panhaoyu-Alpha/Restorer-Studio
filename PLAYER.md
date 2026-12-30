# Restorer Player 1.0.0

免启动建造支持 Windows、Linux（均有 x64 和 ARM64）和 Android。内置 Java 版协议客户端可直连或通过同机 ViaProxy 连接，也可单独选择 MCC。投影建造无需启动 Minecraft 图形客户端，无需 Servux 或服务端模组。ViaProxy 路径需要 Java 运行时。工具不会安装或分发 Minecraft 游戏本体。

快照、预发布和 RC 可用内置协议直连。选择快照后，界面会停用不支持它的 ViaProxy 与 MCC。手动改回受支持的正式版可恢复。每个版本的协议号、包编号和手持物品编号分别来自对应原版注册表。最新版本可能暂时只开放存档、RCON 和 AI。详见 UNIVERSAL.md。

## 没有 Azure 订阅时

| 方式 | 适用条件 |
| --- | --- |
| 存档副本 | 提供已关闭的 Java 世界 ZIP，最大 1 GiB。 |
| 玩家进服 → 获授权的离线私服 | 服务器本来就采用离线验证，且你有使用该角色和自动建造的授权。不需要 Azure。 |
| RCON | 服主提供管理端口和密码。仅限可信内网或 VPN。 |
| 玩家进服 → 正版 · ViaProxy | Java 版 26.1 到 26.4.1 的七个正式版。自带 Java，安卓内嵌 Termux 终端核心。 |
| 玩家进服 → 正版 · MCC | x64 桌面自动模式采用 2.0 EA13，支持至 26.3。519 脚本只用于手动配对，支持到 26.2。 |
| 玩家进服 → 正版直连 · Client ID | 项目需配置获批的公开应用 ID。玩家只需拥有 Java 版游戏及相应服务器权限，无需个人 Azure 订阅。 |

本次交付没有预置已获批的微软应用 ID。请勿将第三方启动器的 ID 用于本项目。离线登录不能用于需要正版验证的服务器。程序不会更改服务器验证设置，也不会提供登录插件的密码。

## 正版建造测试版

推荐先在有备份的测试世界放一个普通方块。导入投影，进入「免启动建造 → 玩家进服 → 正版 · ViaProxy」，填入主机、游戏端口、本人 Java 版角色名、真实版本、维度和坐标。选择指令或快捷栏，核对预览，勾选确认后点击「确认连接并建造」。保持 Restorer 运行。请提前把角色停在合适的位置，退出该角色其他在线会话。

- **Windows / Linux** 完整解压，保留 java25。使用自带 Temurin 25.0.6 EA。自动 MCC 使用 2.0 EA13 的经典控制台，按角色名和维度限制每条指令，根据英文回执统计结果，异常或超时中止。
- **Android** 打开「启动器」查看内置 Java，点「打开 Termux 终端」后可点「检测 Java」。ViaProxy 使用独立进程，无需打开终端。终端包含 Termux 模拟器、视图与 PTY，使用 Android 系统 shell。未集成完整 apt/pkg 软件仓库。ARM 手机和 x86_64 使用 OpenJDK 25.0.5.1。32 位 x86 用 OpenJDK 21.0.13.1 兼容模式。
- **确认建造后** ViaProxy 首次下载约 51 MiB 的 JAR，使用临时任务目录。请根据应用显示的设备码前往微软官方页面授权。返回工作台等待角色核对。

- **MCC 手动配对** 已在本机使用 MCC 519 时可选择这条路径。用正版账号在 MCC 进入预览目标，保存 Restorer.cs 到 MCC 工作目录，然后在 MCC 输入 `/script Restorer.cs`。脚本会复核主机名、端口、角色与协议。请使用明确的主机和端口，避免 SRV 重定向。脚本仅将等待中的系统指令回执交给本机 Restorer。若同时使用其他依赖 MCC 数据包事件的脚本，建议先关闭其他脚本。结束后手动退出 MCC 并删除脚本。
- 配对文件只用于本次已确认任务，等待配对最长 10 分钟。它们含有临时本机配对信息，不要转发。不要向任何人发送密码、验证码、配对文件或令牌。若提示的应用或操作与本人发起的请求不符，请取消。使用第三方应用仍需要微软和 Minecraft 服务可用，需本人有正版许可、多人权限与服务器授权。
- ViaProxy 与 MCC 分别通过自己的登录功能处理授权。内置直连才使用项目 ID。Restorer 不读取启动器的账号缓存。ViaProxy 会将账号数据写入任务临时目录，正常结束时清理，强制退出或崩溃可能残留进程或临时文件。ViaProxy 仅绑定 127.0.0.1 的临时端口，本机其他进程可能连接该端口，只能在可信个人设备上使用。不要转发端口。需要停用时优先点取消并等待进程退出。手动启动的 MCC 使用用户自己的缓存设置。
- 首次下载会核对固定版本的 SHA-256。也可自行从以上发布页下载到用户主目录下的 `.restorer/via/ViaProxy-3.5.1.jar` 或 `.restorer/mcc-ea13/` 下对应的原始文件名。请保留 MCC 下载包的原始文件名。安卓的 ViaProxy 缓存位于应用私有目录。工具不分发这些上游程序。

## 操作

1. 导入可信投影，设置区域、镜像和替换策略，进入「免启动建造」。需要时可先在编辑器调整。
2. 选择「玩家进服」。输入主机名或 IP，以及实际游戏端口。请直接指定目标服务器端口，不自动解析 SRV、转服或代理附加参数。在「玩家进服 · Java 版本」选「快照版」「预发布 / RC」或「正式版」，确认实际版本号、目标维度和坐标。角色应提前停在该维度的安全位置，退出该账号的其他在线会话。
3. 选择认证方式。离线私服填写本人的角色名并确认授权。选择「正版直连 · Client ID」时由 Restorer 发起设备代码登录，微软官方验证页负责确认。不会启动 Minecraft 或读取启动器的账号文件。
4. 选择建造方式并核对缩略图、边界和数量。勾选确认后才会进服。请先备份世界。手机操作时保持应用在前台。取消、断线和报错不会回滚已执行的操作。工具不会自动重试召唤实体。
5. Android 使用独立应用 ID io.litematica.restorer.studio，与 Studio 0.5.2 和 0.5.3 使用相同证书，可与其他包名的旧应用并存。跨应用无法继承数据、使用情况访问权限和原有 FCL/ZL2 配对。新功能不需要配对。若使用旧版采集功能，请从新包重新导出配对文件。

### 两种玩家建造方式

- 玩家指令适合有相应权限的角色。需要执行权限、原版指令反馈和已加载的区块。先逐区块执行只读检查，再按计划发送指令，核对原版反馈。无法识别反馈时停止。玩家指令有长度限制，过大的 NBT 可能需要改用存档副本。成功条数指回执数量，不保证投影状态逐格一致。
- 快捷栏放置使用角色现有材料，不需要管理端口。仅处理原地 4.5 格内可见的普通实心方块，有可点击的相邻支撑面且目标为空气。根据版本支持约 170 至 190 种简单方块，表在 restorer/packet_ids.py。请把材料放进快捷栏，避免背包里有附魔或自定义组件。需关闭实体和方块实体写入或使用不含这类数据的选区。不走路、不飞行、不自动传送、不拆除已有方块。地形遮挡、特殊背包、组件、地皮保护或服务端不同步都可能使任务中止。无法保护角色免受摔落、怪物或其他游戏伤害。
- 不代替用户接受服务器规则。要求强制资源包、交互式登录插件、转服或额外模组握手的服务器可能无法使用。实体重复生成、红石、液体、重力与游戏更新仍需在备份中检查。

## 微软直连配置（仅项目 Client ID 方式需要）

1. 项目负责人访问 https://entra.microsoft.com/ ，使用有应用注册权限的 Microsoft Entra 目录。如果你已有学校或单位提供的目录，需要得到管理员许可。没有可用目录时可以了解 https://azure.microsoft.com/free/ 的免费开户条件。注册应用通常无需另付费，不需要部署虚拟机或付费服务器。账户条件、验证方式和费用以微软页面为准。
2. 新注册应用 Restorer，选择支持个人 Microsoft 账户的类型。在身份验证高级设置中允许公共客户端流。此版本使用设备代码授权和 XboxLive.signin，无需创建客户端密钥，也无需回调服务器。
3. 复制「应用程序（客户端）ID」。前往 https://aka.ms/mce-reviewappid 按实际情况提交 Java 游戏服务接口审核。项目网址、源码和隐私声明请填自己真实可访问的地址。不要声称已获批准。
4. 获批后在「玩家进服」填写公开 ID，或在发布前将 restorer/account.py 中的 APPLICATION_ID 设置为这个 ID，再重新编译。用户点「登录 Microsoft」，按提示使用微软官方页面完成验证。不要在聊天中发送密码、一次性验证码或令牌。
5. 如果微软授权后 Minecraft 服务仍拒绝请求，请检查应用授权、Xbox 资料、家庭设置、Java 版许可及角色档案。使用「退出账号」移除本次应用会话。退出应用不会撤销微软账户中已授予的应用权限。

### 英文用途说明草稿

Restorer is an independent tool for previewing user-provided Minecraft Java Edition structures and building them on worlds or servers where the user is authorized to do so. Players can sign in using their own Microsoft accounts through the public-client device authorization flow. Restorer uses Xbox and Minecraft services to obtain the Java profile and authenticate a short-lived multiplayer session. Its built-in headless connection uses ordinary player interactions or commands allowed by the server. The user reviews the destination and explicitly confirms the build before joining. Restorer does not collect Microsoft passwords, request refresh tokens, distribute Minecraft game files, or use other launchers' accounts. It stores session tokens in process memory and does not send them to the target game server. The app is not affiliated with Mojang or Microsoft.

## 验证范围

当前兼容范围见 [Universal 说明](UNIVERSAL.md)。
