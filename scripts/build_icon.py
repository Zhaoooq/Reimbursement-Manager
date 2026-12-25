"""Export the workbench title-bar vector at native Windows icon sizes."""
from pathlib import Path
import struct
import sys

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QGuiApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from reimbursement_manager.ui.workbench.chrome import titlebar_logo_pixmap


def build_icon() -> bytes:
    sizes = (16, 20, 24, 32, 40, 48, 64, 80, 96, 128, 256)
    header = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    images = bytearray()
    for size in sizes:
        original = titlebar_logo_pixmap(size, dpr=4).toImage()
        image = original.scaledToWidth(size, Qt.TransformationMode.SmoothTransformation)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise RuntimeError(f"Could not encode the {size}px icon")
        offset = 6 + 16 * len(sizes) + len(images)
        header.extend(struct.pack("<4B2H2I", size % 256, size % 256, 0, 0, 1, 32,
                                  buffer.size(), offset))
        images.extend(bytes(buffer.data()))
    return bytes(header + images)


if __name__ == "__main__":
    application = QGuiApplication([])
    out = ROOT / "src/reimbursement_manager/ui/resources/icons/BaoGo.ico"
    out.write_bytes(build_icon())
    preview = ROOT / "docs/assets/app-icon.png"
    if not titlebar_logo_pixmap(128, dpr=2).save(str(preview)):
        raise RuntimeError("Could not export the README icon")
