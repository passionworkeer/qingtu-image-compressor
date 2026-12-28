# QingTu Image Compressor

[简体中文](README.md) · [Downloads](https://github.com/passionworkeer/qingtu-image-compressor/releases) · [Contributing](CONTRIBUTING.md) · [Privacy and security](SECURITY.md)

Make a smaller copy of a photo collection without flattening its folders. QingTu processes images locally, leaves the originals in place and records the outcome for each file. Choose files in the desktop window or run a batch without a display.

**The size target applies to each image.** The default is 1 MB (1,000,000 bytes). Animations, multipage scans and some high-bit-depth images are copied intact and can exceed that limit. Check the report before uploading to a service with a strict size cap.

## Try a small folder first

Check [Releases](https://github.com/passionworkeer/qingtu-image-compressor/releases) for your operating system and CPU architecture. The packaging scripts target macOS and Windows. Published binaries may predate the current source. If no suitable binary is available, use the source instructions below. If macOS cannot verify the app, check the download's origin and review [Apple’s guidance](https://support.apple.com/en-us/102445).

1. Put a test photo and a transparent PNG in a folder called `photos`. Select the folder in the window or drop it onto the app if native drag and drop is available.
2. Set a target such as `0.8` MB. The result goes next to the source folder by default. Alternatively, choose an existing folder outside the source tree. Avoid the root of a drive.
3. Compare orientation, small text and transparent edges. Open `_压缩报告.csv` to see source and output paths, status, byte counts, target and notes. A second run creates a numbered output folder.

```text
photos/
  day1/portrait.jpg
  logo.png
photos_已压缩/
  day1/portrait.jpg
  logo.png
  _压缩报告.csv
```

Names can change after conversion, shortening or collision handling. Keep the source tree. Ordinary non-image files are usually omitted.

## Run from source

Use Python 3.11 or later. The desktop app needs Tcl/Tk in the selected Python installation. Headless batches do not require a display.

```sh
git clone https://github.com/passionworkeer/qingtu-image-compressor.git
cd qingtu-image-compressor
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

On Windows, run the following from the repository root in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

If Tk itself is missing, create the environment with a Tk-enabled Python. If only the native drag-and-drop extension fails, select files or folders with the buttons.

## Run a batch

The example assumes that `photos` and a separate output parent called `exports` already exist. After `python -m pip install .` in the virtual environment, `qingtu` can replace `python app.py`.

```sh
python app.py --batch "./photos" --target-mb 0.8 --output-dir "./exports" --result-json "./exports/summary.json"
```

| Option | Meaning |
| --- | --- |
| `--batch` | One file or one folder. Omit to open the desktop window. |
| `--target-mb` | Per-image decimal megabytes. Minimum 0.01, default 1. |
| `--output-dir` | Existing directory in which to create the result folder. For a folder batch it must be outside the source tree. |
| `--result-json` | Optional summary file with an existing parent. Keep it outside the input tree and away from the original file. Recognized previous summaries can be replaced. Use distinct names to keep a history. |

Read JSON from stdout in a terminal, or supply `--result-json` for a windowed Windows build. Check the exit code before consuming the result.

| Exit | Next step |
| --- | --- |
| `0` | Check `compressed`, `unchanged` and `other`. Ordinary non-images count as `other` and do not trigger an error by themselves. |
| `2` | Inspect `preserved`, `skipped`, `errors` and `fatal_error`. Compare `processed` with `total` and open the CSV at `report`. Command syntax errors can also return 2 with usage text instead of JSON. |
| `1` | Review `error`, paths, target and write permissions. If publishing the summary failed, images may already exist. Check `output` before retrying. |

## What happens to each image

- Supported single-frame images already within the target are copied byte for byte. Incorrect extensions may be fixed. Copies can retain sensitive metadata, including location.
- JPEG uses 4:4:4 sampling and quality levels from 82 to 95. WebP tries lossless encoding first. PNG processing aims to preserve transparency, palette and color information. Oversize images may be resized with Lanczos resampling.
- HEIC, HEIF, AVIF, TIFF and BMP decoding depends on available codecs. Re-encoding may produce JPEG or PNG. Check the notes for format changes and color profile issues. Re-encoding takes EXIF orientation into account.
- Multi-frame GIFs, multipage images and oversize high-bit-depth images are preserved where possible. The pixel guard is 120,000,000 pixels per frame. Scanning filters out system files such as AppleDouble sidecars. Inspect the report for unrecognized input.

## Development and license

[Desktop and arguments](app.py) · [Headless runner](qingtu_batch.py) · [Compression and file handling](compressor.py) · [Tests and packaging](CONTRIBUTING.md) · [Issues](https://github.com/passionworkeer/qingtu-image-compressor/issues)

QingTu uses the [MIT license](LICENSE). Review the licenses for the versions and native libraries you distribute, including [Pillow](https://github.com/python-pillow/Pillow), [pillow-heif](https://github.com/bigcat88/pillow_heif), [tkinterdnd2](https://github.com/petasis/tkinterdnd2) and [PyInstaller](https://www.pyinstaller.org/).
