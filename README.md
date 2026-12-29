# Codex Sentinel · 模型哨兵

Windows x64 桌面工具。可以对比同一模型在不同时间、不同思考强度下的表现，也可以只查看本机 Codex 会话的上下文占用和工具调用情况。

[下载 Windows x64 版](https://github.com/wowusun233/CodexSentinel/releases/latest) · [使用说明](使用说明.md) · [版本记录](CHANGELOG.md) · [第三方组件](licenses/NOTICE.txt)

下载 `CodexSentinel.exe` 即可运行，无需安装 Python。升级时先右击托盘图标退出旧版。若要核对下载内容，可在 PowerShell 运行 `Get-FileHash .\CodexSentinel.exe -Algorithm SHA256`，与同一版的 `SHA256SUMS.txt` 比较。

## 从哪里开始

| 想了解什么 | 在程序中选择 | 可以看到什么 |
| --- | --- | --- |
| 最近会话是否变慢 | 会话监测 | 指定会话、上下文占用条、首个 Token 耗时、重试与工具失败 |
| 同配置下是否连续退步 | 能力测试 | 八项得分、自适应难度、历史基线与连续下降提示 |
| 输出与哪些已知模型接近 | 指纹检测 | Dubias 库内候选、匹配情况和有效样本数 |
| 两次生成的成品差别 | 鹈鹕动画 | 单独打开 HTML 原作、与参考作品盲评、查看完整回复 |

指纹匹配、耗时和一次盲评都无法单独证明后端模型身份、路由或能力下降。比较前请核对请求模型、思考强度、题面与测试配置。

## 鹈鹕骑行测试

每组使用一个新建的空目录。唯一的用户提示词是

> 创建一个 HTML，内容是: SVG 绘制一个鹈鹕骑自行车的 2D 动画。

CLI 仍会附带内置说明。本机应用先保存动画测试的完整最终回复，再提取 HTML。历史作品可直接打开或另存原作。对比报告带有播放和评分控件。打开 HTML 时，浏览器会运行作品脚本，也可能加载网络资源。

随程序提供 9 个模型的 51 份参考作品，已包含在仓库中。查看参考作品和比对历史作品不需要调用模型。主动测试会使用所选服务的额度。日常会话监测仅读取本机记录。

## 在 Windows 上构建

安装 64 位 Python 3.14。在项目根目录用 PowerShell 执行

~~~powershell
.\build.ps1 -Install
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -q
.\release\CodexSentinel.exe --self-test .\qa
~~~

构建结果固定写入 `release\CodexSentinel.exe`。依赖安装完成后，运行 `.\build.ps1` 即可重新构建。离线自检在临时数据库中运行，不发起模型请求。日常测试使用已登录的本机 Codex CLI，详见[使用说明](使用说明.md)。

## 项目文件

- `app.py`、`dashboard.py`、`pages.py` 负责 Windows 桌面界面。
- `engine.py`、`benchmark.py` 与 `ledger.py` 负责测试、基线和本地存储。
- `motion_cli.py`、`motion_report.py`、`visual_ui.py` 和 `source_view.py` 负责动画测试、作品对照与原文查看。
- `bank/` 和 `reference/` 存放随程序分发的参考资源。个人历史、测试输出和构建目录不纳入版本控制。

本项目独立开发，与 OpenAI、Dubias 无隶属关系。Dubias 的许可见 [LICENSE-Dubias.txt](LICENSE-Dubias.txt)。其他第三方组件各自的许可见 [licenses](licenses/)。
