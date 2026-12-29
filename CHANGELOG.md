# 版本记录

主分支保存当前代码。历史版本从当时的源码压缩包导入，已核对各版文件树。提交时间反映导入时间。版本号链接指向对应的原始快照。

| 版本 | 主要变化 |
| --- | --- |
| v2.2.3 | 设置页滚轮默认滚动页面。左键点选数字框或下拉框后才能用滚轮调值，点空白处或切走后恢复滚动页面。 |
| [v2.2.2](https://github.com/wowusun233/CodexSentinel/tree/d270dfccb258efe92cbfb68fd7515d0524e107a4) | 保留模型完整回复，支持原作直开和导出，修复对比页内 SVG 引用显示问题。 |
| [v2.2.1](https://github.com/wowusun233/CodexSentinel/tree/06c6a2ea3d3640949682c20edd7cc0ecc52b0972) | 内置 51 份参考动画，可按模型和思考强度筛选。 |
| [v2.2.0](https://github.com/wowusun233/CodexSentinel/tree/7451eee853f333d5629a3db78330d4e768a3ba9e) | 每个测试使用独立空目录，支持 HTML 动画和盲评。 |
| [v2.1.0](https://github.com/wowusun233/CodexSentinel/tree/42bec33a66ffb273a1166386aeeea399140af887) | 支持静态鹈鹕作品对照。 |
| [v2.0.0](https://github.com/wowusun233/CodexSentinel/tree/a68531780ba8aa92f7e47213d4af72d007ba46c8) | 增加自适应能力测试、基线和预警。 |
| [v1.0.0](https://github.com/wowusun233/CodexSentinel/tree/f3b42825f0461a14527fbcfdf5ef233b571adb1d) | 模型指纹检测与会话监测。 |

迁移至 Git 后，单文件构建统一输出到 `release/CodexSentinel.exe`，同目录的 `SHA256SUMS.txt` 可用于校验文件。开发时使用 `build-cache/`、`qa/` 存放本地构建缓存与测试输出。
