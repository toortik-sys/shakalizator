![Shakalizator — original on the left, JPEG compression and added noise on the right](preview.png)

[Русский](README.md) · **English**

# Shakalizator

Give a photo the blocky look of a heavily compressed JPEG, then add as much grain as you like. Move either slider to compare the original on the left with a live preview on the right. Images stay on your computer and keep their original resolution.

[Download ZIP](https://github.com/toortik-sys/shakalizator-github/archive/refs/heads/main.zip) · [Installation](#installation) · [How to use](#how-to-use)

## Installation

You'll need **64-bit Windows** and **Python 3.10 or later**.

1. Extract the entire ZIP archive. Keep `third_party` next to `main.py`. It contains the encoder used to save and copy images.
2. Open PowerShell in the folder containing `main.py` and run these commands once.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Double-click **`Запустить.bat`** to open the app. Use the same file for future launches.

## How to use

The interface is in Russian. Drop an image into the window, click **Выбрать файл** (Choose file), or paste with **Ctrl+V**. The app accepts JPEG, PNG, WebP, BMP, GIF, and TIFF. Transparent areas appear white in the JPEG.

| Slider | What it does |
| --- | --- |
| **Сжатие** (JPEG quality) | Drag left for stronger artifacts. **0** gives the strongest effect and **100** the cleanest image. |
| **Шум** (Noise) | Adds grain after compression. **0** turns it off and **100** applies the most grain. |

Click **Сохранить JPG** (Save JPG) to save a file or **Скопировать в буфер** (Copy to clipboard) to paste the result into a chat or an editor.

## Preview and export

Pillow generates the live preview in memory. The **≈** symbol marks an estimated file size. Saving or copying uses MozJPEG, so the final file size and fine details may differ slightly from the preview.

Includes [MozJPEG 4.0.3 for Windows x64](third_party/mozjpeg/THIRD_PARTY_NOTICES.md) · [Codec license](third_party/mozjpeg/LICENSE.md) · [IJG documentation](third_party/mozjpeg/README.ijg)

This software is based in part on the work of the Independent JPEG Group.
