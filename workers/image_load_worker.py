"""Load RAW or raster images away from the GUI thread."""

from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThread, QThreadPool, QSize, Signal
from PySide6.QtGui import QImage

from core.image_loader import (
    extract_embedded_preview,
    load_image,
    read_raster_preview,
    read_raw_half_preview,
)
from core.raw_decoder import read_raw_metadata
from models.image_data import JPEG_EXTENSIONS, RAW_EXTENSIONS, RASTER_EXTENSIONS


class _SeedSignals(QObject):
    ready = Signal(str, QImage)


class _RawSeedTask(QRunnable):
    """Half-size RAW render feeding the floating decode card's mini scan.

    Runs on its own thread next to the full decode so the embedded preview
    and the big image are never delayed by it.
    """

    def __init__(self, path: str) -> None:
        super().__init__()
        self.path = path
        self.signals = _SeedSignals()

    def run(self) -> None:
        image = read_raw_half_preview(self.path)
        if image is not None and not image.isNull():
            self.signals.ready.emit(self.path, image)


class ImageLoadWorker(QThread):
    preview_ready = Signal(str, QImage)
    raw_seed_ready = Signal(str, QImage)
    loaded = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        path: str | Path,
        preview_size: QSize | None = None,
        *,
        skip_raster_preview: bool = False,
    ) -> None:
        super().__init__()
        self.path = str(path)
        self.preview_size = QSize(preview_size) if preview_size is not None else QSize()
        self.skip_raster_preview = skip_raster_preview
        self._seed_pool = QThreadPool()
        self._seed_pool.setMaxThreadCount(1)
        self._seed_task: _RawSeedTask | None = None

    def _relay_seed(self, path: str, image: QImage) -> None:
        self.raw_seed_ready.emit(path, image)

    def run(self) -> None:
        try:
            if Path(self.path).suffix.lower() in RAW_EXTENSIONS:
                task = _RawSeedTask(self.path)
                task.signals.ready.connect(self._relay_seed)
                self._seed_task = task
                self._seed_pool.start(task)
            # RAW files carry a camera JPEG that can be shown immediately while
            # the full-resolution demosaic below keeps running.
            preview = extract_embedded_preview(self.path)
            if (
                preview is None
                and not self.skip_raster_preview
                and Path(self.path).suffix.lower() in RASTER_EXTENSIONS
            ):
                preview = read_raster_preview(self.path, self.preview_size)
            if preview is not None:
                self.preview_ready.emit(self.path, preview)
            result = load_image(
                self.path,
                output_bps=8,
                read_paired_metadata=True,
            )
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.loaded.emit(result)


class PairImageLoadWorker(QThread):
    """Low-priority background decode for a RAW/JPEG counterpart."""

    loaded = Signal(object)
    metadata_ready = Signal(str, object)
    failed = Signal(str, str)

    def __init__(self, path: str | Path, source_path: str | Path) -> None:
        super().__init__()
        self.path = str(path)
        self.source_path = str(source_path)

    def run(self) -> None:
        target = Path(self.path)
        if (
            target.suffix.lower() in RAW_EXTENSIONS
            and Path(self.source_path).suffix.lower() in JPEG_EXTENSIONS
        ):
            try:
                metadata = read_raw_metadata(target)
            except Exception:
                metadata = None
            if metadata is not None:
                self.metadata_ready.emit(self.source_path, metadata)
        try:
            loaded = load_image(self.path, output_bps=8)
        except Exception as exc:
            self.failed.emit(self.path, str(exc))
            return
        self.loaded.emit(loaded)
