# UsageTime

Windows 桌面屏幕使用时间统计工具。本仓库是 [DABIAN-afk/usagetime](https://github.com/DABIAN-afk/usagetime) 的个人改进分支，保留上游历史与来源；不是原作者的官方发行版。

首个个人预发布版本：**v0.1.0-beta.1**。这个版本号独立于上游的 v1.x 编号。

当前 `master` 源码已加入“小马盯盯”桌面小组件；已有 `v0.1.0-beta.1` 下载包不包含此功能。体验小组件请按下文从源码运行或自行构建。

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
- “小马盯盯”桌面小组件：今日累计时长、今日前四应用的 2×2 图标与时长、蓝色进度条。
- 修复睡眠恢复、系统时钟跳变、暂停、清空和写入失败等计时边界。

统计的是前台使用时间，不能把所有后台进程运行时间都算作使用。采样约 0.25 秒、约每 5 秒保存，快速切换仍存在采样误差。

## 桌面小组件

启动当前源码版后，在本体“设置”顶端开启“桌面小组件”，按 Win+D 回到桌面查看。小组件留在桌面层，普通窗口可以覆盖它；拖动空白区域可调整位置，开关和位置会保存。关闭设置开关可隐藏小组件，从托盘退出时随主程序一起退出。

小组件复用原有监控器与统计数据，不创建第二个计时器。磨砂背景只读取系统静态壁纸并在内存中处理，不截取前台窗口，也不更改壁纸；无法读取时使用浅色材质。主界面继续使用原有的不透字灰色材质。

目前只针对 Windows 桌面环境实现；其它 Windows 版本、真实混合 DPI 多屏、动态壁纸及不同 Explorer 环境尚未全面实机覆盖。验证范围见 [桌面小组件验证记录](docs/VALIDATION-widget.md)。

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

当前源码保留 AVIF 解码，以支持读取该格式的系统壁纸；继续裁剪未加载的非中英文 Qt 翻译，保留软件 OpenGL、平台、设备、SVG、网络/TLS、字体和加密依赖。未启用 UPX，也没有改成运行时自解压的单文件程序。旧版 AVIF 裁剪的体积数据不能套用于小组件版。

## 验证与已知范围

当前源码已有 162 项测试，覆盖监控、存储、计时边界、图标、界面、动画、桌面挂载与壁纸处理；2026-11-30 的源码回归全部通过。小组件备份版曾分别通过同一套 162 项源码测试与冻结测试，两次执行不代表 324 项独立用例。详细日期和实机边界见 [桌面小组件验证记录](docs/VALIDATION-widget.md)；旧预发布包的验证仍见 Release 的 `VALIDATION.md`。自动测试不能替代所有 Windows 版本、显卡、远程桌面、虚拟机和触摸设备上的实机验收。

## 来源与许可

上游 README 声明 MIT；上游快照没有单独 LICENSE 或版权年份，本分支不虚构上游版权声明。完整来源与该限制见 [UPSTREAM.md](UPSTREAM.md)。第三方组件继续遵循各自许可证，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 和 [LICENSES](LICENSES)。Qt/PySide 使用动态库，许可和对应源码获取方式随发布包提供。

## 界面预览

以下为当前界面，使用自动验证生成的示例数据，不包含个人使用记录：

![今日统计](docs/images/daily.png)
![应用时段详情](docs/images/details.png)
![设置](docs/images/settings.png)

桌面小组件预览使用合成统计与合成壁纸，不包含个人使用记录：

![小马盯盯桌面小组件](docs/images/desktop-widget.png)

历史修改说明见 [CHANGELOG.md](CHANGELOG.md)。
