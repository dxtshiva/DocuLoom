"""Settings card for the compression level and target size."""
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QSpinBox

from doculoom import engine
from doculoom.engine.compress import CUSTOM_DEFAULT, LEVELS
from doculoom.ui.sections import section

OFF, CUSTOM = "Off", "Custom"
DPI_RANGE = (36, 600)
QUALITY_RANGE = (10, 100)
MAX_TARGET_MB = 2000
BYTES_PER_MB = 1_000_000


class CompressionCard:
    """Level, DPI, quality, and target size controls inside one card."""

    def __init__(self, title, include_off):
        self.frame, form = section(title)
        self.level = QComboBox()
        self.level.addItems(([OFF] if include_off else []) + list(LEVELS) + [CUSTOM])
        self.dpi = QSpinBox()
        self.dpi.setRange(*DPI_RANGE)
        self.dpi.setSuffix(" DPI")
        self.quality = QSpinBox()
        self.quality.setRange(*QUALITY_RANGE)
        self.target = QDoubleSpinBox()
        self.target.setRange(0, MAX_TARGET_MB)
        self.target.setDecimals(1)
        self.target.setSingleStep(0.5)
        self.target.setSuffix(" MB")
        self.target.setSpecialValueText("None")
        form.addRow("Level", self.level)
        form.addRow("Images", self.dpi)
        form.addRow("Quality", self.quality)
        form.addRow("Target size", self.target)
        self._custom = CUSTOM_DEFAULT
        self._shown = None
        self.level.setCurrentText(OFF if include_off else "Balanced")
        self.level.currentTextChanged.connect(self._apply_level)
        self._apply_level(self.level.currentText())

    def _apply_level(self, name):
        if self._shown == CUSTOM:
            self._custom = (self.dpi.value(), self.quality.value())
        self._shown = name
        dpi, quality = LEVELS.get(name, self._custom)
        self.dpi.setValue(dpi)
        self.quality.setValue(quality)
        for widget in (self.dpi, self.quality):
            widget.setEnabled(name == CUSTOM)
        self.target.setEnabled(name != OFF)

    def settings(self, image_output="keep"):
        """Return the chosen Compression, or None when compression is off."""
        if self.level.currentText() == OFF:
            return None
        return engine.Compression(
            self.dpi.value(), self.quality.value(), round(self.target.value() * BYTES_PER_MB), image_output
        )
