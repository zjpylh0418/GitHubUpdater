# GitHub 软件管家

一个 Windows 桌面小工具：管理那些通过 **GitHub Releases** 分发的软件，自动检查更新、下载安装，并支持一键回滚到上一个版本。

只依赖 Python 标准库（tkinter + urllib），不需要额外安装依赖。

## 功能

- **软件清单**：粘贴 `owner/repo` 或仓库链接即可加入列表，支持自定义显示名、安装包筛选规则、安装目录。
- **检查更新**：读取仓库最新 Release，与本地记录版本比对，区分「有更新 / 已是最新 / 未安装」。
- **下载与安装**
  - 便携版（`.zip`）：自动解压到 `<安装目录>/current`，旧版本整目录移到 `backups/` 备份。
  - 安装包（`.exe` / `.msi`）：下载保存后由你确认运行安装程序。
- **回滚**：从备份里选任意历史版本切回，当前版本同样留档，可以再切回来。
- **卸载**：清单式确认 → 调用官方卸载程序 → 清理目录 / 注册表项 / 快捷方式，动手前自动导出注册表备份（`.reg`），可在「关于 → 注册表备份」还原。
- **下载加速**：内置镜像前缀（gh-proxy / ghfast 等），只影响本工具的下载链接，失败自动回落直连；也可填写自己的 HTTP 代理（不改系统代理）。
- **深浅主题**：设置页一键切换。
- **Token 支持**：填 GitHub Token 后接口额度从 60 次/小时 提升到 5000 次/小时，设置页输入框旁有获取步骤。
- **扫描本地**：从注册表读出已安装程序，能识别 GitHub 仓库的可以直接纳入管理；识别不出的也能先加进来，之后补填仓库地址。
- **特别关注**：勾选几个软件后台定时查更新（1 / 3 / 5 / 10 小时或自定义间隔），有更新会提示，侧栏显示红点数量。主窗口最小化时会用屏幕右下角的浮窗提醒，6 秒自动消失，点一下回到主窗口。
- **关闭行为可选**：关窗时询问「最小化 / 退出」，可记住选择，也能在设置里随时改。

## 界面

深色主题（默认）：

![软件库](assets/screenshot.png)

## 下载

不想装 Python 的话，直接到 [Releases](../../releases) 下载单文件绿色版：

- 最新版：[v0.1.0](https://github.com/zjpylh0418/GitHubUpdater/releases/tag/v0.1.0)
- 文件名：`GitHubUpdater.exe`（11 MB 左右，双击即用，无需安装）

> GitHub 的 Release 附件名不支持中文，所以线上文件叫 `GitHubUpdater.exe`，下载后可以自行改名。

## 使用

1. 双击 `GitHubUpdater.exe`（或源码运行 `python main.py`）。
2. 点「添加软件」，粘贴仓库地址，例如 `GopeedLab/gopeed`。
3. 列表里会显示当前版本与最新版本，点「下载安装」或「更新」。
4. 想退回旧版本时点「回滚」，选择要恢复的版本。
5. 不再需要时点「卸载」，按清单确认清理范围。

## 从源码运行

```bash
python main.py
```

需要 Python 3.10+（自带 tkinter）。Windows 上也可以双击 `run.bat`。

不想看到命令行黑框的话，可以自己在项目根目录建一个快捷方式：目标填 `pythonw.exe`，
参数填 `"<项目路径>\main.py"`，起始位置填项目根目录，图标选 `assets\icon.ico`。

## 打包 exe

```bash
pip install pyinstaller
pyinstaller --noconfirm --clean --onefile --windowed ^
  --icon assets/icon.ico --add-data "assets;assets" ^
  --name GitHubUpdater main.py
```

产物在 `dist/GitHubUpdater.exe`，单文件，目标机器无需安装 Python。

## 目录结构

```
GitHubUpdater/
├── main.py                  # 入口
├── ghupdater/
│   ├── config.py            # 配置与本地数据
│   ├── net.py               # HTTP、下载、进度、镜像回退
│   ├── github.py            # Release 查询、安装包筛选、版本比较
│   ├── installer.py         # 安装 / 备份 / 回滚
│   ├── uninstaller.py       # 卸载与注册表清理
│   └── ui/                  # tkinter 界面
├── tests/test_core.py       # 核心逻辑单元测试
└── assets/                  # 图标
```

## 数据存放

| 内容 | 位置 |
| --- | --- |
| 配置（清单、主题、镜像等） | `%APPDATA%\GitHubUpdater\config.json` |
| 注册表备份 | `%APPDATA%\GitHubUpdater\backups\` |
| 卸载日志 | `%APPDATA%\GitHubUpdater\uninstall_log.json` |
| 软件本体 | 默认 `%USERPROFILE%\Apps\<软件名>`，可在设置中修改 |

## 已知限制

- 只处理 Release 里现成的安装包/压缩包，**不支持源码编译类项目**。
- 自动解压只支持 `.zip`；`.7z` / `.rar` 会提示手动解压。
- 安装包版本（exe/msi）的回滚需要重新运行旧的安装程序，无法静默替换。
- 卸载会清理能明确识别的文件、注册表项和快捷方式，但不保证覆盖第三方组件、系统级服务或驱动。
- 检查更新依赖 GitHub API，匿名额度 60 次/小时，列表较大时建议填 Token。

## 免责声明

本工具通过 GitHub 公开接口获取 Release 信息并下载安装包，**不内置任何代理节点，不修改系统网络配置**。镜像加速仅对本工具拼接的下载链接生效。

请遵守所在地法律法规以及各软件自身的开源许可协议。卸载功能涉及删除文件与注册表项，操作前请确认清单，重要数据请自行备份。

## License

[MIT](LICENSE)