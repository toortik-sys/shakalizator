from __future__ import annotations

import io
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import numpy as np
except ImportError:  # fallback for existing installs before requirements are refreshed
    np = None
from PIL import Image, ImageChops, ImageOps, UnidentifiedImageError
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, QRunnable, QThreadPool, QTimer, Qt, Signal, QRectF
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStyle,
    QStyleOptionSlider,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)


BG = "#130f19"
PANEL = "#1d1725"
PANEL_2 = "#281f33"
TEXT = "#fbf5ff"
MUTED = "#b2a5bb"
ACCENT = "#f28bd8"
LAVENDER = "#b59aff"


def format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} Б"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} КБ"
    return f"{size / (1024 * 1024):.2f} МБ"


def open_image(path: str) -> Image.Image:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        if image.mode in ("RGBA", "LA") or "transparency" in image.info:
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, "white")
            background.paste(rgba, mask=rgba.getchannel("A"))
            return background
        return image.convert("RGB")


def image_from_clipboard(qimage: QImage) -> Image.Image:
    encoded = QByteArray()
    buffer = QBuffer(encoded)
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        raise ValueError("Не удалось открыть временный буфер для изображения.")
    saved = qimage.save(buffer, "PNG")
    buffer.close()
    if not saved:
        raise ValueError("Не удалось прочитать изображение из буфера обмена.")
    with Image.open(io.BytesIO(bytes(encoded))) as source:
        rgba = source.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background


def add_noise(image: Image.Image, noise_amount: int, noise_field: Image.Image | None = None) -> tuple[Image.Image, Image.Image | None]:
    result = image.convert("RGB")
    if noise_amount > 0:
        if noise_field is None or noise_field.size != result.size:
            if np is None:
                noise_field = Image.effect_noise(result.size, 48)
            else:
                width, height = result.size
                rng = np.random.default_rng()
                values = rng.normal(128, 48, (height, width)).clip(0, 255).astype(np.uint8)
                noise_field = Image.fromarray(values)
        factor = noise_amount / 100
        table = [max(0, min(255, round(128 + (value - 128) * factor))) for value in range(256)]
        noise = noise_field.point(table)
        noise_rgb = Image.merge("RGB", (noise, noise, noise))
        result = ImageChops.add(result, noise_rgb, scale=1.0, offset=-128)
    return result, noise_field


def encode_mozjpeg(image: Image.Image, quality: int) -> bytes:
    encoder = Path(__file__).parent / "third_party" / "mozjpeg" / "cjpeg-static.exe"
    if not encoder.is_file():
        raise FileNotFoundError(f"Не найден встроенный кодек MozJPEG: {encoder}")
    with tempfile.TemporaryDirectory(prefix="shakalizator_") as temp_dir:
        input_path = Path(temp_dir) / "input.png"
        output_path = Path(temp_dir) / "output.jpg"
        image.convert("RGB").save(input_path, format="PNG")
        process = subprocess.run(
            [str(encoder), "-quality", str(max(0, min(100, quality))), "-outfile", str(output_path), str(input_path)],
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if process.returncode != 0 or not output_path.is_file():
            detail = process.stderr.strip() or process.stdout.strip() or "кодек не создал файл"
            raise RuntimeError(f"MozJPEG завершился с ошибкой: {detail}")
        return output_path.read_bytes()


def encode_preview_jpeg(image: Image.Image, quality: int) -> bytes:
    """Fast, full-resolution in-memory JPEG used only for the live preview."""
    buffer = io.BytesIO()
    image.convert("RGB").save(
        buffer, format="JPEG", quality=max(0, min(100, quality)),
        subsampling=2, optimize=False, progressive=False,
    )
    return buffer.getvalue()


def add_noise_to_jpeg(data: bytes, noise_amount: int, noise_field: Image.Image | None) -> tuple[bytes, Image.Image | None]:
    if noise_amount <= 0:
        return data, noise_field
    with Image.open(io.BytesIO(data)) as compressed:
        processed, noise_field = add_noise(compressed.convert("RGB"), noise_amount, noise_field)
    # Noise is baked in after the first JPEG pass. Use the fast in-memory encoder
    # for that final pass; don't run MozJPEG on the original again.
    return encode_preview_jpeg(processed, 96), noise_field


class WorkerSignals(QObject):
    finished = Signal(int, str, int, int, bytes, bytes, object)
    failed = Signal(int, str, str)


class EncodeJob(QRunnable):
    def __init__(self, image: Image.Image, quality: int, noise_amount: int, job_id: int,
                 mode: str = "preview", base_jpeg: bytes | None = None,
                 noise_field: Image.Image | None = None):
        super().__init__()
        # The window keeps each source immutable; hold a reference instead of
        # copying a potentially huge bitmap on the UI thread.
        self.image = image if base_jpeg is None else None
        self.noise_amount = noise_amount
        self.quality = quality
        self.job_id = job_id
        self.mode = mode
        self.base_jpeg = base_jpeg
        self.noise_field = noise_field
        self.signals = WorkerSignals()

    def run(self):
        try:
            if self.base_jpeg is not None:
                base = self.base_jpeg
            elif self.mode == "preview":
                base = encode_preview_jpeg(self.image, self.quality)
            else:
                base = encode_mozjpeg(self.image, self.quality)
            data, noise_field = add_noise_to_jpeg(base, self.noise_amount, self.noise_field)
            self.signals.finished.emit(self.job_id, self.mode, self.quality, self.noise_amount, base, data, noise_field)
        except Exception as exc:  # surfaced in the UI
            self.signals.failed.emit(self.job_id, self.mode, str(exc))


class PreviewImage(QLabel):
    def __init__(self):
        super().__init__("Перетащи сюда изображение\nили нажми «Выбрать файл»")
        self.setObjectName("imageView")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setWordWrap(True)
        self._source = QPixmap()

    def set_source(self, pixmap: QPixmap):
        self._source = pixmap
        self.clear()
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        # The available area also changes when the file size label appears.
        area = self.contentsRect().size()
        if not self._source.isNull() and not area.isEmpty():
            self.setPixmap(self._source.scaled(
                area, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            ))


class Preview(QFrame):
    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("previewCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)
        header = QHBoxLayout()
        self.title = QLabel(title)
        self.title.setObjectName("previewTitle")
        if not title:
            self.title.hide()
        self.size_label = QLabel("—")
        self.size_label.setObjectName("sizeLabel")
        self.size_label.hide()
        header.addWidget(self.title)
        header.addStretch()
        header.addWidget(self.size_label)
        layout.addLayout(header)
        self.image = PreviewImage()
        layout.addWidget(self.image, 1)
        self.dimensions = QLabel("")
        self.dimensions.setObjectName("dimensions")
        layout.addWidget(self.dimensions)

    def set_image(self, pixmap: QPixmap, size: str, dimensions: str):
        self.size_label.setText(size)
        self.size_label.show()
        self.dimensions.setText(dimensions)
        self.image.set_source(pixmap)

    def clear(self, text: str):
        self.image.set_source(QPixmap())
        self.image.setText(text)
        self.size_label.clear()
        self.size_label.hide()
        self.dimensions.setText("")


class CircularSlider(QSlider):
    """Draw a genuinely circular handle, independent of the Windows native style."""

    DIAMETER = 14

    def paintEvent(self, _event):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        style = self.style()
        groove = style.subControlRect(
            QStyle.ComplexControl.CC_Slider, option,
            QStyle.SubControl.SC_SliderGroove, self,
        )
        handle = style.subControlRect(
            QStyle.ComplexControl.CC_Slider, option,
            QStyle.SubControl.SC_SliderHandle, self,
        )
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center_y = handle.center().y()
        half = handle.width() / 2
        start_x = groove.left() + half
        end_x = groove.right() - half
        center_x = handle.center().x()
        track_color = QColor("#40364a")
        fill_color = QColor(LAVENDER if self.objectName() == "noiseSlider" else ACCENT)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(QRectF(start_x, center_y - 3, max(0, end_x - start_x), 6), 3, 3)
        painter.setBrush(fill_color)
        if option.upsideDown:
            fill_rect = QRectF(center_x, center_y - 3, max(0, end_x - center_x), 6)
        else:
            fill_rect = QRectF(start_x, center_y - 3, max(0, center_x - start_x), 6)
        painter.drawRoundedRect(fill_rect, 3, 3)
        diameter = self.DIAMETER
        handle_rect = QRectF(
            center_x - diameter / 2,
            center_y - diameter / 2,
            diameter,
            diameter,
        )
        painter.setPen(QPen(fill_color, 2))
        painter.setBrush(QColor(TEXT))
        painter.drawEllipse(handle_rect)
        painter.end()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Шакализатор")
        self.setMinimumSize(860, 650)
        self.resize(1120, 780)
        self.setAcceptDrops(True)
        self.original: Image.Image | None = None
        self.source_path: Path | None = None
        self.source_size = 0
        self.preview_bytes: bytes | None = None
        self.output_bytes: bytes | None = None
        self.preview_base_cache: dict[int, bytes] = {}
        self.noise_field: Image.Image | None = None
        self.full_base_quality: int | None = None
        self.full_base_jpeg: bytes | None = None
        self.pending_action: tuple[str, str | None] | None = None
        self.job_id = 0
        self.pool = QThreadPool.globalInstance()
        self.pool.setMaxThreadCount(1)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(35)
        self.debounce.timeout.connect(self._encode)

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(30, 24, 30, 24)
        outer.setSpacing(18)
        left_panel = QWidget()
        left_panel.setMinimumWidth(0)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(16)
        outer.addWidget(left_panel, 1)

        self.result_view = Preview("")
        self.result_view.setMinimumWidth(0)
        self.result_view.clear("Сжатое превью")
        outer.addWidget(self.result_view, 1)

        top = QVBoxLayout()
        brand = QHBoxLayout()
        heading = QLabel("Шакализатор")
        heading.setObjectName("heading")
        brand.addWidget(heading)
        brand.addStretch()
        top.addLayout(brand)
        top.addSpacing(6)
        header_actions = QHBoxLayout()
        header_actions.addStretch()
        self.open_button = QPushButton("＋  Выбрать файл")
        self.open_button.setObjectName("primaryButton")
        self.open_button.setFixedWidth(160)
        self.open_button.clicked.connect(self.choose_file)
        header_actions.addWidget(self.open_button)
        self.paste_button = QPushButton("Вставить из буфера")
        self.paste_button.setObjectName("primaryButton")
        self.paste_button.setFixedWidth(175)
        self.paste_button.setToolTip("Вставить изображение из буфера обмена (Ctrl+V)")
        self.paste_button.clicked.connect(self.paste_clipboard)
        header_actions.addWidget(self.paste_button)
        top.addLayout(header_actions)
        left_layout.addLayout(top)
        self.original_view = Preview("")
        left_layout.addWidget(self.original_view, 1)

        controls = QFrame()
        controls.setObjectName("controlCard")
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(18, 16, 18, 16)
        controls_layout.setSpacing(12)
        row = QHBoxLayout()
        label = QLabel("СЖАТИЕ")
        label.setObjectName("controlTitle")
        self.level_label = QLabel("50")
        self.level_label.setObjectName("levelValue")
        row.addWidget(label)
        row.addStretch()
        row.addWidget(self.level_label)
        row.addWidget(QLabel("/ 100"))
        controls_layout.addLayout(row)
        self.slider = CircularSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(50)
        self.slider.valueChanged.connect(self._slider_changed)
        controls_layout.addWidget(self.slider)

        noise_row = QHBoxLayout()
        noise_title = QLabel("ШУМ")
        noise_title.setObjectName("controlTitle")
        self.noise_label = QLabel("0")
        self.noise_label.setObjectName("noiseValue")
        noise_row.addWidget(noise_title)
        noise_row.addStretch()
        noise_row.addWidget(self.noise_label)
        noise_row.addWidget(QLabel("/ 100"))
        controls_layout.addLayout(noise_row)
        self.noise_slider = CircularSlider(Qt.Orientation.Horizontal)
        self.noise_slider.setObjectName("noiseSlider")
        self.noise_slider.setRange(0, 100)
        self.noise_slider.setValue(0)
        self.noise_slider.valueChanged.connect(self._noise_changed)
        controls_layout.addWidget(self.noise_slider)
        left_layout.addWidget(controls)

        bottom = QVBoxLayout()
        bottom.setSpacing(8)
        self.status_label = QLabel("Открой файл или вставь картинку через Ctrl+V")
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(0)
        self.status_label.setFixedHeight(34)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bottom.addWidget(self.status_label)
        actions = QHBoxLayout()
        actions.addStretch()
        self.copy_button = QPushButton("Скопировать в буфер")
        self.copy_button.setObjectName("copyButton")
        self.copy_button.setFixedWidth(175)
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self.copy_result)
        actions.addWidget(self.copy_button)
        self.save_button = QPushButton("Сохранить JPG")
        self.save_button.setObjectName("saveButton")
        self.save_button.setFixedWidth(140)
        self.save_button.setEnabled(False)
        self.save_button.clicked.connect(self.save_result)
        actions.addWidget(self.save_button)
        bottom.addLayout(actions)
        left_layout.addLayout(bottom)

        self.setStyleSheet(f"""
            QWidget#root {{ background: {BG}; color: {TEXT}; font-family: 'Segoe UI'; font-size: 14px; }}
            QLabel#heading {{ color: #e5c7ff; font-size: 26px; font-weight: 750; letter-spacing: -0.5px; }}
            QLabel#subtitle {{ color: {MUTED}; font-size: 13px; }}
            QFrame#previewCard, QFrame#controlCard {{ background: {PANEL}; border: 1px solid #382b43; border-radius: 16px; }}
            QLabel#previewTitle, QLabel#controlTitle {{ color: #c7b8d1; font-weight: 700; font-size: 11px; letter-spacing: 1.2px; }}
            QLabel#sizeLabel {{ color: {ACCENT}; font-size: 12px; font-weight: 650; }}
            QLabel#imageView {{ color: #b5a8bf; background: {PANEL_2}; border-radius: 10px; font-size: 13px; }}
            QLabel#dimensions {{ color: {MUTED}; font-size: 11px; }}
            QLabel#levelValue {{ color: {ACCENT}; font-size: 22px; font-weight: 750; }}
            QLabel#noiseValue {{ color: {LAVENDER}; font-size: 22px; font-weight: 750; }}
            QLabel#scaleLabel {{ color: {MUTED}; font-size: 11px; }}
            QLabel#status {{ color: {MUTED}; font-size: 12px; }}
            QSlider {{ min-height: 22px; }}
            QSlider::groove:horizontal {{ height: 6px; border-radius: 3px; background: #40364a; }}
            QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
            QSlider::handle:horizontal {{ background: {TEXT}; border: 2px solid {ACCENT}; width: 14px; height: 14px; min-width: 14px; max-width: 14px; min-height: 14px; max-height: 14px; margin: -7px 0; padding: 0; border-radius: 9px; }}
            QSlider#noiseSlider::sub-page:horizontal {{ background: {LAVENDER}; border-radius: 3px; }}
            QSlider#noiseSlider::handle:horizontal {{ border-color: {LAVENDER}; }}
            QPushButton {{ border: 0; border-radius: 10px; padding: 8px 10px; font-weight: 650; }}
            QPushButton#primaryButton {{ background: #30243b; color: {TEXT}; }}
            QPushButton#primaryButton:hover {{ background: #40304e; }}
            QPushButton#copyButton {{ background: {ACCENT}; color: #251329; }}
            QPushButton#copyButton:hover {{ background: #f7a8e4; }}
            QPushButton#saveButton {{ background: {LAVENDER}; color: #211735; padding-left: 20px; padding-right: 20px; }}
            QPushButton#saveButton:hover {{ background: #c8b5ff; }}
            QPushButton:disabled {{ background: #39303f; color: #82778c; }}
        """)
        QShortcut(QKeySequence.StandardKey.Paste, self, self.paste_clipboard)

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Открыть изображение", "",
            "Изображения (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff);;Все файлы (*)",
        )
        if path:
            self.load_path(path)

    def load_path(self, path: str):
        if self.pending_action is not None:
            return
        try:
            image = open_image(path)
            self.original = image
            self.source_path = Path(path)
            self.source_size = Path(path).stat().st_size
            self.preview_base_cache.clear()
            self.noise_field = None
            self.full_base_quality = None
            self.full_base_jpeg = None
            self._show_original()
            self._request_encode()
            self.status_label.setText(f"{Path(path).name}  ·  PNG, WebP и другие форматы будут сохранены как JPEG")
        except Exception as exc:
            QMessageBox.critical(self, "Не удалось открыть изображение", str(exc))

    def paste_clipboard(self):
        if self.pending_action is not None:
            return
        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData()
        if mime.hasImage():
            try:
                self.original = image_from_clipboard(clipboard.image())
                self.source_path = None
                self.source_size = 0
                self.preview_base_cache.clear()
                self.noise_field = None
                self.full_base_quality = None
                self.full_base_jpeg = None
                self._show_original()
                self._request_encode()
                self.status_label.setText("Изображение из буфера обмена")
            except Exception as exc:
                QMessageBox.critical(self, "Не удалось вставить изображение", str(exc))
        elif mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile():
                    self.load_path(url.toLocalFile())
                    return
            self.status_label.setText("В буфере обмена нет локального изображения")
        else:
            self.status_label.setText("В буфере обмена нет изображения — скопируй картинку и нажми Ctrl+V")

    def _show_original(self):
        if self.original is None:
            return
        preview = self.original.copy()
        preview.thumbnail((1500, 1200), Image.Resampling.LANCZOS)
        self.original_view.set_image(
            self._to_pixmap(preview),
            format_bytes(self.source_size) if self.source_size else "из буфера",
            f"{self.original.width} × {self.original.height}",
        )

    @staticmethod
    def _to_pixmap(image: Image.Image) -> QPixmap:
        data = image.convert("RGB").tobytes("raw", "RGB")
        qimage = QImage(data, image.width, image.height, image.width * 3, QImage.Format.Format_RGB888).copy()
        return QPixmap.fromImage(qimage)

    def _slider_changed(self, value: int):
        self.level_label.setText(str(value))
        self._request_encode()

    def _noise_changed(self, value: int):
        self.noise_label.setText(str(value))
        self._request_encode()

    def _request_encode(self):
        if self.original is None or self.pending_action is not None:
            return
        self.job_id += 1
        self.preview_bytes = None
        self.output_bytes = None
        self.save_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        self.status_label.setText("Собираю JPEG-превью…")
        self.debounce.start()

    def _encode(self):
        if self.original is None:
            return
        quality = self.slider.value()
        noise_amount = self.noise_slider.value()
        cached_base = self.preview_base_cache.get(quality)
        job = EncodeJob(self.original, quality, noise_amount, self.job_id, "preview", cached_base, self.noise_field)
        job.signals.finished.connect(self._encoded)
        job.signals.failed.connect(self._encode_failed)
        self.pool.start(job)

    def _encoded(self, job_id: int, mode: str, quality: int, noise_amount: int,
                 base: bytes, data: bytes, noise_field: Image.Image | None):
        if job_id != self.job_id:
            return
        if mode == "full":
            self.full_base_quality = quality
            self.full_base_jpeg = base
            if noise_field is not None:
                self.noise_field = noise_field
            self.output_bytes = data
            self.result_view.size_label.setText(format_bytes(len(data)))
            action = self.pending_action
            self.pending_action = None
            self.open_button.setEnabled(True)
            self.slider.setEnabled(True)
            self.noise_slider.setEnabled(True)
            self.save_button.setEnabled(self.preview_bytes is not None)
            self.copy_button.setEnabled(self.preview_bytes is not None)
            if action and action[0] == "save":
                try:
                    Path(action[1]).write_bytes(data)
                    self.status_label.setText(f"Сохранено: {Path(action[1]).name}")
                except OSError as exc:
                    QMessageBox.critical(self, "Не удалось сохранить файл", str(exc))
            elif action and action[0] == "copy":
                image = QImage()
                if image.loadFromData(data, "JPEG"):
                    QApplication.clipboard().setImage(image)
                    self.status_label.setText("Полноразмерный JPEG скопирован в буфер обмена")
                else:
                    QMessageBox.critical(self, "Не удалось скопировать", "Не получилось прочитать готовый JPEG.")
            return

        self.preview_base_cache[quality] = base
        while len(self.preview_base_cache) > 3:
            oldest_quality = next(iter(self.preview_base_cache))
            if oldest_quality == quality and len(self.preview_base_cache) > 1:
                oldest_quality = next(key for key in self.preview_base_cache if key != quality)
            self.preview_base_cache.pop(oldest_quality, None)
        if noise_field is not None:
            self.noise_field = noise_field
        self.preview_bytes = data
        self.output_bytes = data
        preview = QImage.fromData(data, "JPEG")
        if preview.isNull():
            self._encode_failed(job_id, mode, "Не получилось прочитать JPEG-превью.")
            return
        self.result_view.set_image(
            QPixmap.fromImage(preview), f"≈ {format_bytes(len(data))}",
            f"{preview.width()} × {preview.height()}  ·  JPEG",
        )
        detail = f"сжатие {quality} · шум {noise_amount} · размер {format_bytes(len(data))}"
        self.status_label.setText(detail)
        self.save_button.setEnabled(True)
        self.copy_button.setEnabled(True)

    def _encode_failed(self, job_id: int, mode: str, error: str):
        if job_id == self.job_id:
            if mode == "full":
                self.pending_action = None
                self.open_button.setEnabled(True)
                self.slider.setEnabled(True)
                self.noise_slider.setEnabled(True)
                self.save_button.setEnabled(self.preview_bytes is not None)
                self.copy_button.setEnabled(self.preview_bytes is not None)
            self.status_label.setText("Ошибка обработки изображения")
            QMessageBox.critical(self, "Ошибка JPEG-сжатия", error)

    def copy_result(self):
        if self.preview_bytes is None or self.pending_action is not None:
            return
        self._start_full_encode("copy", None)

    def save_result(self):
        if self.preview_bytes is None or self.pending_action is not None:
            return
        base = self.source_path.stem if self.source_path else "shakalized"
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить результат", f"{base}_shakal.jpg", "JPEG (*.jpg *.jpeg)")
        if not path:
            return
        if Path(path).suffix.lower() not in (".jpg", ".jpeg"):
            path = str(Path(path).with_suffix(".jpg"))
        self._start_full_encode("save", path)

    def _start_full_encode(self, action: str, path: str | None):
        if self.original is None:
            return
        self.debounce.stop()
        self.pending_action = (action, path)
        self.job_id += 1
        quality = self.slider.value()
        noise_amount = self.noise_slider.value()
        cached_base = self.full_base_jpeg if self.full_base_quality == quality else None
        job = EncodeJob(self.original, quality, noise_amount, self.job_id, "full", cached_base, self.noise_field)
        job.signals.finished.connect(self._encoded)
        job.signals.failed.connect(self._encode_failed)
        self.open_button.setEnabled(False)
        self.slider.setEnabled(False)
        self.noise_slider.setEnabled(False)
        self.save_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        self.status_label.setText("Готовлю полноразмерный JPEG для сохранения…")
        self.pool.start(job)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.load_path(url.toLocalFile())
                event.acceptProposedAction()
                return


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Шакализатор")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

