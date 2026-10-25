# UsageTime

Windows 桌面屏幕使用时间统计工具。本仓库是 [DABIAN-afk/usagetime](https://github.com/DABIAN-afk/usagetime) 的个人改进分支，保留上游历史与来源；不是原作者的官方发行版。

首个个人预发布版本：**v0.1.0-beta.1**。这个版本号独立于上游的 v1.x 编号。

## 下载与使用

1. 打开 [Releases](https://github.com/cbb1255/usagetime/releases)。
2. 下载 `UsageTime-v0.1.0-beta.1-windows-x64.zip`，完整解压到可写目录。
3. 运行 `UsageTracker.exe`。请保留旁边完整的 `_internal` 目录；无需安装 Python。

程序启动后自动统计前台应用时间。再次打开会唤醒已有实例；关闭面板、最小化和托盘行为保持原设计。暂停、继续和退出可从托盘菜单操作。`--background` 仅后台启动。

首次下载的独立发布程序没有 Windows 发布者代码签名，Windows 可能显示 SmartScreen 提示。请核对本仓库 Release 中的 SHA-256；不需要关闭安全软件。

## 功能

- 今日和近 7 天使用统计、每小时分布与应用排行。
- 查看某应用每天总时长，以及各段使用的开始、结束和持续时间。
- 暂停/继续、忽略列表、空闲阈值和窗口标题隐私选项。
- 单实例唤醒、系统托盘、开机自启。
- 圆形图标、统一灰色磨砂界面、可关闭的窗口及页面动画。
- 修复睡眠恢复、系统时钟跳变、暂停、清空和写入失败等计时边界。

统计的是前台使用时间，不能把所有后台进程运行时间都算作使用。采样约 0.25 秒、约每 5 秒保存，快速切换仍存在采样误差。

## 数据与隐私

Windows 发行版的数据保存在 `%APPDATA%\UsageTracker\usage.db`，不上传、不记录键盘内容、不截屏。开启“保存窗口标题”后才保留标题。不要把自己的数据库和日志上传到仓库或 issue。

升级前建议备份数据目录。旧数据库迁移会保留备份；已经产生的历史误计无法凭空还原。独立测试可用 `USAGETIME_DATA_DIR` 指定另一目录，它也隔离实例互斥和唤醒。

## 从源码运行

推荐 **Windows x64 + Python 3.12**。本版不提供 Linux 或 iOS 构建。

```powershell
git clone https://github.com/cbb1255/usagetime.git
cd usagetime
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

从源码运行时，默认把 `usage.db` 放在源码目录；Windows 发行版默认使用上文的 AppData 目录。需要指定数据位置或与日常程序隔离时，先设置 `USAGETIME_DATA_DIR`。

## 构建 Windows 单目录包

安装 Python 3.12 后运行 `build.bat`，或在 PowerShell 中执行：

```powershell
py -3.12 -m venv .venv
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:USAGETIME_DATA_DIR = Join-Path $PWD '.build-data'
.\.venv\Scripts\python.exe -B -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -B generate_icon.py
.\.venv\Scripts\python.exe -B -m unittest discover -v
.\.venv\Scripts\python.exe -B -m PyInstaller app.spec --clean --noconfirm
```

输出为 `dist/UsageTracker/`。使用固定版本公开依赖，不需要旧的 dist、私人审计目录或其他机器路径。这里描述的是可重复的构建步骤，不承诺 PE/ZIP 时间戳等字节完全一致。底层 DLL 也取决于 Python 发行版和 Windows 构建环境，发布前应核对实际依赖清单。

打包只排除经核查未使用的 AVIF 和未加载的非中英文 Qt 翻译；保留软件 OpenGL、平台、设备、SVG、网络/TLS、字体和加密依赖。未启用 UPX，也没有改成运行时自解压的单文件程序。

## 验证与已知范围

已有 77 项测试覆盖监控、存储、计时边界、图标、界面、动画与材质。发布会另做冻结包和页面对照；详情见 Release 的 `VALIDATION.md`。自动测试不能替代所有 Windows 版本、显卡、远程桌面、虚拟机和触摸设备上的实机验收。本版作为预发布收集这些环境的反馈。

## 来源与许可

上游 README 声明 MIT；上游快照没有单独 LICENSE 或版权年份，本分支不虚构上游版权声明。完整来源与该限制见 [UPSTREAM.md](UPSTREAM.md)。第三方组件继续遵循各自许可证，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 和 [LICENSES](LICENSES)。Qt/PySide 使用动态库，许可和对应源码获取方式随发布包提供。

## 界面预览

以下为当前界面，使用自动验证生成的示例数据，不包含个人使用记录：

![今日统计](docs/images/daily.png)
![应用时段详情](docs/images/details.png)
![设置](docs/images/settings.png)

历史修改说明见 [CHANGELOG.md](CHANGELOG.md)。
