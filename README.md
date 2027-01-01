<h1 align="center">Restorer Studio</h1>

<p align="center"><strong>把 Minecraft Java 版的建筑存成投影，改好图纸，再带到下一个世界。</strong></p>

<p align="center">
  <img alt="文档适用版本 0.2.0" src="https://img.shields.io/badge/Studio-0.2.0-23695D?style=flat-square">
  <img alt="支持 Android、Windows 和 Linux" src="https://img.shields.io/badge/Android%20%C2%B7%20Windows%20%C2%B7%20Linux-263A40?style=flat-square">
</p>

<p align="center">
  <a href="https://github.com/Sys-SetupWin11/Restorer-Studio/releases">下载发行包</a> ·
  <a href="#快速上手">快速上手</a> ·
  <a href="#从源码运行">从源码运行</a> ·
  <a href="https://github.com/Sys-SetupWin11/Restorer-Studio/issues">反馈问题</a>
</p>

搬一座塔，最难判断的可能是塔基会不会压住地下仓库。Restorer Studio 可以把投影和存档里的方块逐格对照，在地图上标出会被替换或清空的位置。发现落点不合适，就移动建筑、调整朝向，或改成只填空气，再生成一份新的世界副本。

**只想改图纸也可以。** 打开投影、逐层查看、替换材料和导出文件都能在本机完成，无需登录或启动 Minecraft。

## 安装

在 [Releases](https://github.com/Sys-SetupWin11/Restorer-Studio/releases) 中选择对应系统的附件。下表列出 **0.2.0** 的标准文件名。可用平台以发行页实际附件为准。Android 正式包需通过原签名校验。

| 平台 | 安装包 | 启动方式 |
| --- | --- | --- |
| Android 8.0 及以上 | `Restorer-Studio-Android.apk` | 安装后打开 **Restorer Studio** |
| Windows x64 / ARM64 | `Restorer-Studio-Windows.zip` | 完整解压，运行 `windows/Restorer.exe` |
| Linux x64 / ARM64 | `Restorer-Studio-Linux.tar.gz` | 解压进入 `linux` 目录，执行 `./Restorer` |

发行包内置 Python 和 Java。桌面端会在浏览器中打开本机工作台，使用期间请保留启动窗口。若浏览器没有自动打开，可复制终端显示的本机地址。

<details>
<summary>从旧版 Android 迁移</summary>

自 0.1.0 起使用包名 `io.litematica.restorer.studio.mobile`，可与其他包名的旧版并存。请先从旧版导出需要的投影。新应用需要重新登录。使用实时采集时，请先移除旧的 JVM 配对参数，再为新应用配置一次。

</details>

## 施工手册与造型工具

在编辑器打开 [施工手册](FIELDBOOK.md)，可以按层或区块拆分任务，查找方块坐标，检查悬空沙砾和含水方块，或导出不带库存的选区副本。备料清单可跨项目导入库存，估算缺料要用多少潜影盒。选区编辑增加了阶梯、穹顶、双色铺装等九种造型。

Android 工作台分为五个页面。主界面可继续本次编辑、打开启动器采集或进入玩家登录。本版保留现有应用 ID 和应用名，测试包使用临时证书，请参阅 [安装注意事项](android/CI.md)。

## 快速上手

在[海岬灯塔](static/island.litematic)里找到藏着的指南针，再把红白相间的塔身换成青白配色。

1. 在「工作台」点 **打开灯塔示例**。默认预演包含 **1,648 个方块**。拖动模型查看外观，切换楼层检查内部。
2. 点 **查看物品与 NBT**，搜索 `compass`。查看箱内物品和槽位，点「定位到本层」找到箱子。
3. 定位后只选中了箱子这一格。切回「完整模型」，点 **全选**，将 `red_concrete` 替换为 `cyan_concrete`，点 **应用到预演**。这次会换掉 **134 个红色混凝土方块**。
4. 打开 **备料清单**。搜索 `stone`，在名称恰好为 `stone` 的一行填入已备数量 `10`，剩下的 212 个会折算成 **3 组加 20 个**。可勾选「只看缺料」，也可导出完整 CSV。
5. 点 **导出 .litematic**，另存改色后的灯塔。想试试合并建筑，可以再导入[小屋示例](examples/demo_house.litematic)。

桌面快捷键　<kbd>R</kbd> 旋转视图　<kbd>[</kbd> / <kbd>]</kbd> 切层　<kbd>Ctrl</kbd> + <kbd>Z</kbd> 撤销　<kbd>Ctrl</kbd> + <kbd>Y</kbd> 重做

## 把建筑带进工作台

| 起点 | 操作 |
| --- | --- |
| 已有图纸 | 导入 Litematica 投影 `.litematic` 或原版结构 `.nbt`。按区域旋转、镜像、裁剪、堆叠和合并，或用笔刷逐格修改。 |
| 已有世界 | 指定两个对角点，从存档或已连接的游戏中采集建筑。导出前可检查方块实体、容器物品和普通实体。 |
| 只有一个想法 | 在「AI 设计」中指定尺寸、材料和朝向，预览后提出修改要求，再载入编辑器。可以先试用离线样例，生成新方案需要兼容 Chat Completions 的模型服务。 |

### Android 上采集 FCL 和 ZL2

在「采集」页选中 **FCL** 或 **Zalith Launcher 2**，再根据要采集的内容选择入口。

- **已保存的单人世界**　授权 Shizuku 或 Root 后，选择世界和维度即可。也可以点「无权限 · 选择存档目录」，用系统文件选择器打开世界副本。刚改过的建筑请先保存。
- **实时游戏或多人世界**　首次点「实时配对」，保存专用 JAR，把应用复制的参数粘贴到对应实例的 JVM 参数栏。重启游戏并进入世界，回来看到「游戏已连接」后点「直接采集」。

多人采集只包含角色有权获取的数据。未同步的容器物品会标记为未知。配对 JAR 含本机密钥，请勿公开分享。详见 [Android 使用说明](android/README.md)。

## 选择建造方式

| 目标 | 推荐方式 | 建造前要检查什么 |
| --- | --- | --- |
| 先看看放进自己世界的效果 | **存档副本** | 退出世界，导入完整的世界 ZIP，核对落点图。完成后下载新 ZIP，原文件保持不变。 |
| 用游戏角色进服 | **玩家进服** | 核对版本、维度和坐标。有指令权限可用玩家指令，近距离放置普通方块可使用快捷栏已有材料。 |
| 在已打开的游戏里还原 | **游戏连接** | 核对游戏进程、当前世界和指令权限，保持目标区块已加载。 |
| 管理自己的服务器 | **RCON** | 需要服务端开启 RCON，并使用可信网络。请勿将管理密码发到 Issues。 |
| 先审核每条操作 | **导出函数** | 导出 `.mcfunction`，检查指令后自行加入数据包。 |

**ViaProxy 登录**　使用内置 ViaProxy 时，可以直接点「确认连接并建造」。核对角色成功后会在进服前保存登录，不必先点测试。登录记录没有本地倒计时，微软授权失效且无法续期时需重新登录。ViaProxy 仅支持已适配的正式版，其他连接方式见[玩家进服指南](PLAYER.md)。

> [!IMPORTANT]
> 请只在自己的世界或明确允许自动建造的服务器使用。启用「自动确认服务器规则」前，请先阅读并同意该服务器的规则。
>
> **写入前备份世界。** 放置空气可能清除已有方块，替换容器可能覆盖物品。取消任务只能停止后续操作。第一次建造建议先用存档副本试建。

## 从源码运行

建议使用 Python 3.12。在项目根目录创建虚拟环境并安装依赖。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Windows PowerShell 将第二行换成 `.\.venv\Scripts\Activate.ps1`。需要手动选择浏览器时，可运行 `python app.py --port 0 --no-browser`，然后打开终端显示的地址。工作台只监听 `127.0.0.1`。

运行编辑与采集测试可使用以下命令。

```bash
python -m unittest -v tests.test_studio tests.test_capture
```

## 项目文档

- [采集、编辑与存档写入](GUIDE.md) — 选区、方块状态、物品和实体的处理方式
- [玩家进服与登录](PLAYER.md) — 版本兼容性、账号授权和常见连接问题
- [三端构建](UNIVERSAL.md) · [Android 构建](android/README.md) — 运行环境、打包和验证
- [第三方组件与许可](COMPONENTS.md) — 依赖来源、版本与许可说明

欢迎提交 [Issue](https://github.com/Sys-SetupWin11/Restorer-Studio/issues)。请附上系统、软件版本、Minecraft 完整版本号、操作步骤和错误提示。分享日志或截图前，请遮盖服务器地址、设备码与账号信息。

Restorer Studio 是独立项目，与 Mojang 或 Microsoft 无官方隶属关系。项目不包含 Minecraft 游戏本体。
