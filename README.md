# 轻图 · 批量图片压缩

[English](README_EN.md) · [下载已有版本](https://github.com/passionworkeer/qingtu-image-compressor/releases) · [贡献指南](CONTRIBUTING.md) · [隐私与安全](SECURITY.md)

给报名系统准备一批不超过 1 MB 的照片，或者给多层相册生成一套小图。轻图在本机读取图片，按原有目录结构另存副本，并为每一项记录处理结果。你可以用窗口选择文件，也可以在没有桌面的机器上运行批处理。

**目标大小按单张计算。** 默认 1 MB 等于 1,000,000 字节。动图、多页扫描件、部分高位深图片会原样保留，可能超过目标。需要严格限额时，交付前先检查报告。

## 第一次用，先试一个小文件夹

前往 [Releases](https://github.com/passionworkeer/qingtu-image-compressor/releases) 核对版本、平台和 CPU 架构。构建脚本面向 macOS 和 Windows，发布页上的旧包可能与当前源码有差异。若没有匹配的包，可从源码运行。macOS 提示无法验证来源时先核实文件，参考 [Apple 的安全说明](https://support.apple.com/en-us/102445)。

1. 建一个 `photos` 文件夹，放入测试用照片和一张带透明背景的 PNG。打开轻图，选择这个文件夹。支持拖放的环境也可以直接拖入。
2. 输入目标大小，例如 `0.8` MB。默认在源目录旁生成新目录，也可以选择源目录以外已存在的导出位置。不要直接选择磁盘根目录。
3. 处理结束后打开结果目录，对比照片方向、文字清晰度和透明边缘。查看 `_压缩报告.csv` 里的原大小、新大小、目标字节数和说明。再次压缩同名文件夹时会生成编号目录。

```text
photos/                         原图
  day1/portrait.jpg
  logo.png
photos_已压缩/                  第一次输出示例
  day1/portrait.jpg
  logo.png
  _压缩报告.csv
```

实际名称会随格式转换、过长路径或重名调整。非图片通常不复制，请保留原始目录。

## 从源码启动

需要 Python 3.11+。窗口模式需要当前 Python 自带可用的 Tcl/Tk，批处理无需显示器。

```sh
git clone https://github.com/passionworkeer/qingtu-image-compressor.git
cd qingtu-image-compressor
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Windows PowerShell 中在仓库根目录执行以下命令，无需更改执行策略。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

若提示缺少 Tk，请用带 Tk 的 Python 创建环境。仅拖放扩展加载失败时，仍可点击按钮选择图片或文件夹。

## 在脚本里调用

以下命令假定当前目录有 `photos`，`exports` 是另一个已存在的真实目录。在虚拟环境中执行 `python -m pip install .` 后，也可用 `qingtu` 替代 `python app.py`。

```sh
python app.py --batch "./photos" --target-mb 0.8 --output-dir "./exports" --result-json "./exports/summary.json"
```

| 参数 | 约定 |
| --- | --- |
| `--batch` | 接受一张图片或一个文件夹。省略时启动窗口。 |
| `--target-mb` | 单张目标，最小 0.01 MB，默认 1。 |
| `--output-dir` | 新结果目录的父目录，必须存在。处理文件夹时需放在源目录之外。 |
| `--result-json` | 可选摘要文件。父目录必须存在，文件不能指向原图或位于源目录内。可更新能被识别的轻图摘要，建议每批用独立名称。 |

从终端运行时可直接读取标准输出的 JSON。Windows 窗口版可通过 `--result-json` 收集结果。先判断进程退出码，再解释报告。

| 退出码 | 处理方法 |
| --- | --- |
| `0` | 正常结束。核对 `compressed`、`unchanged` 和 `other`。普通非图片计入 `other`，不会单独导致失败。 |
| `2` | 批处理有 `preserved`、`skipped`、`errors` 或 `fatal_error`。比较 `processed` 与 `total`，打开 `report` 指向的 CSV 逐行检查。命令行语法错误也可能返回 2 并只打印用法。 |
| `1` | 检查 `error` 字段及路径、目标值和写权限。摘要保存失败时，图片可能已经输出，先查 `output` 再决定是否重跑。 |

## 图片会怎样变化

- **已达标的受支持单帧图**原样复制，必要时修正扩展名。复制也会保留可能包含定位信息的元数据。
- **JPEG** 在质量 82–95 范围搜索，采用 4:4:4 采样。**WebP** 先尝试无损，必要时再有损编码。**PNG** 尽量保留透明度、调色板和颜色信息。超出目标时可能按比例缩小尺寸，使用 Lanczos 重采样。
- **HEIC、HEIF、AVIF、TIFF、BMP 等**取决于本机解码支持。需要重编码时可能改为 JPEG 或 PNG。程序会处理 EXIF 方向和色彩配置，异常信息见报告。
- **多帧 GIF、多页图和超标的高位深图**优先保留内容。单帧像素检查上限为 120,000,000。扫描时会过滤 AppleDouble 等系统文件，无法识别的文件请按 CSV 核查。

## 维护与许可

[桌面与参数入口](app.py) · [批处理和摘要](qingtu_batch.py) · [压缩与文件写入](compressor.py) · [测试和打包](CONTRIBUTING.md) · [问题反馈](https://github.com/passionworkeer/qingtu-image-compressor/issues)

采用 [MIT 许可](LICENSE)。运行依赖见 [Pillow](https://github.com/python-pillow/Pillow)、[pillow-heif](https://github.com/bigcat88/pillow_heif)、[tkinterdnd2](https://github.com/petasis/tkinterdnd2)，打包使用 [PyInstaller](https://www.pyinstaller.org/)。分发时请核对所用版本和所包含原生库的许可。
