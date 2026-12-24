from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QImageReader, QPainter


class ImageMergeError(ValueError):
    """Raised when a source image cannot be merged into a PNG."""


class ImageMergeService:
    """Create a top-aligned, side-by-side PNG without changing its sources."""

    def merge(
        self,
        *,
        order_image_path: Path,
        payment_image_path: Path,
        output_path: Path,
    ) -> Path:
        return self.merge_columns([order_image_path], [payment_image_path], output_path)

    def merge_columns(
        self, orders: Sequence[Path], payments: Sequence[Path], output_path: Path
    ) -> Path:
        merged = self.render_columns(orders, payments)
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        # Distinguish repeated generations under the per-item SHA256 constraint.
        merged.setText("reimbursement_manager_output", output.name)
        if not merged.save(str(output), "PNG"):
            raise ImageMergeError(f"无法保存拼图：{output.name}")
        return output

    @staticmethod
    def render_columns(
        orders: Sequence[Path], payments: Sequence[Path], preview_size: QSize | None = None,
        *, allow_partial_preview: bool = False,
    ) -> QImage:
        partial = allow_partial_preview and preview_size is not None and bool(orders or payments)
        if (not orders or not payments) and not partial:
            raise ImageMergeError("每组至少需要一张订单截图和一张支付截图。")
        columns = (orders, payments)
        widths: list[int] = []
        heights: list[int] = []
        for paths in columns:
            width = height = 0
            for path in paths:
                size = QImageReader(str(path)).size()
                if size.isEmpty():
                    raise ImageMergeError(f"无法读取图片：{path.name}")
                width = max(width, size.width())
                height += size.height()
            widths.append(width)
            heights.append(height)
        # Bound the output allocation and stay within Qt's raster paint coordinates.
        width, height = sum(widths), max(heights)
        if max(width, height) > 32767 or width * height > 64_000_000:
            raise ImageMergeError("本组拼图尺寸过大，请拆分为较小的组。")
        if partial and not all(widths):
            # Leave a blank column for the editor's missing-side placeholder.
            widths = [width, width]
            width *= 2
        scale = min(1.0, preview_size.width() / width, preview_size.height() / height) if preview_size else 1.0

        merged = QImage(max(1, round(width * scale)), max(1, round(height * scale)), QImage.Format.Format_ARGB32)
        if merged.isNull():
            raise ImageMergeError("创建拼图时内存不足，请减少本组图片数量。")
        merged.fill("white")
        painter = QPainter(merged)
        try:
            for x, paths in zip((0, widths[0]), columns):
                y = 0
                for path in paths:
                    reader = QImageReader(str(path))
                    size = reader.size()
                    if scale < 1:
                        reader.setScaledSize(QSize(max(1, round(size.width() * scale)),
                                                   max(1, round(size.height() * scale))))
                    image = reader.read()
                    if image.isNull():
                        raise ImageMergeError(f"无法读取 JPG/PNG 图片：{path.name}")
                    painter.drawImage(round(x * scale), round(y * scale), image)
                    y += size.height()
        finally:
            painter.end()

        return merged
