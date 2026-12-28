# 参与轻图开发

一次有用的反馈可以很小。例如一张程序生成的透明图，配上目标字节数、实际结果和一条复现命令，就能把“压缩后颜色不对”变成可以反复验证的用例。

## 报告问题

在 [Issues](https://github.com/passionworkeer/qingtu-image-compressor/issues) 搜索相近的现象。普通问题可用[缺陷模板](.github/ISSUE_TEMPLATE/bug_report.md)或[建议模板](.github/ISSUE_TEMPLATE/feature_request.md)。涉及原图被改写、越界写入或隐私泄露时，请先看[安全说明](SECURITY.md)。

尽量用合成图片或生成脚本。需要描述色彩问题时记录输入模式、ICC、透明通道、EXIF 方向和查看器。涉及磁盘问题时说明本地盘或移动盘、文件系统和剩余空间。无需上传真实相册或完整路径。

## 在独立分支验证

从 `main` 建分支。使用带 Tk 的 Python 3.11+，按[运行说明](README.md)创建虚拟环境，然后在已激活的仓库环境执行以下命令。

```sh
python -m pip install -r requirements-build.txt
python -m pytest -q tests/test_cli.py tests/test_quality.py
python -m pytest -q
git diff --check
```

前一组可以在无显示环境验证批处理和图像质量。全量回归需要 Tk 和图形会话。记录跳过项，尤其是当前系统无法执行的 Windows 测试。

| 变更位置 | 补充验证 |
| --- | --- |
| [压缩引擎](compressor.py) | 用 RGB、RGBA、调色板和多帧样本检查方向、尺寸、色彩、字节数和保留策略。比较源文件哈希，确认未写回。 |
| [摘要与命令行](qingtu_batch.py) | 验证正常输出、需复核和输入错误三类退出码。使用临时目录覆盖已有报告、无关文件、链接、磁盘异常及处理中被改动的摘要。 |
| [桌面入口](app.py) | 在真实窗口测试选择、取消和重复运行。分别记录按钮和原生拖放结果，检查扩展不可用时的回退。 |
| [打包声明](pyproject.toml) | 在新环境安装 wheel，离开源码目录后运行 `qingtu --help` 和一次合成图片批处理，确认三个模块齐全。 |

性能修改请同时给出输入尺寸、模式、目标、编解码库版本、多次计时及输出质量。只有相同输入和编码选项下的结果才便于比较。

## 按目标平台打包

macOS 使用默认输出路径时，以下第二条命令会解压当前架构的 zip，复核签名、编解码和 GUI 启动。构建使用本地临时签名，不能据此推断已公证或另一架构可用。

```sh
bash build-macos.sh
python mac_smoke.py
```

Windows PowerShell 在仓库根目录运行以下命令，再从 `dist` 目录验证 `轻图图片压缩.exe` 以及 `--result-json`。

```powershell
.\build.ps1 -Python '.\.venv\Scripts\python.exe'
```

两套脚本都会先运行测试。构建会更新本地工作目录和产物，请在独立副本操作。脚本见 [macOS](build-macos.sh)、[Windows](build.ps1) 和[包内检查](mac_smoke.py)。

## 提交评审

每个 PR 说明使用场景、修改前后结果、测试环境、未验证的平台及兼容影响。参数或输出语义改变时同步更新[中文](README.md)和[英文](README_EN.md)说明。提交前检查暂存区，排除原始照片、报告、虚拟环境和打包产物。
