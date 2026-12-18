"""Settings cards for the Merge page."""
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QCheckBox, QComboBox, QFontComboBox, QSpinBox

from doculoom import engine
from doculoom.ui.compression_card import CompressionCard
from doculoom.ui.sections import section

MARGIN_RANGE = (0, 50)
FONT_SIZE_RANGE = (6, 72)


def _margin(value):
    box = QSpinBox()
    box.setRange(*MARGIN_RANGE)
    box.setSuffix(" mm")
    box.setValue(value)
    return box


class MergeOptions:
    """Image, text, output, and compression settings for merging."""

    def __init__(self):
        images, form = section("Images")
        self.image_size = QComboBox()
        for label, value in (("Original", "original"), ("A4", "A4"), ("Letter", "Letter")):
            self.image_size.addItem(label, value)
        self.image_size.setCurrentIndex(1)
        self.image_margin = _margin(10)
        self.image_size.currentIndexChanged.connect(
            lambda: self.image_margin.setEnabled(self.image_size.currentData() != "original")
        )
        form.addRow("Page size", self.image_size)
        form.addRow("Margin", self.image_margin)

        text, form = section("Text files")
        self.text_size = QComboBox()
        self.text_size.addItems(["A4", "Letter"])
        self.text_margin = _margin(15)
        self.text_font = QFontComboBox()
        self.text_font.setCurrentFont(QGuiApplication.font())
        self.text_font.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.text_font.setMinimumContentsLength(10)
        self.text_pt = QSpinBox()
        self.text_pt.setRange(*FONT_SIZE_RANGE)
        self.text_pt.setSuffix(" pt")
        self.text_pt.setValue(10)
        form.addRow("Page size", self.text_size)
        form.addRow("Margin", self.text_margin)
        form.addRow("Font", self.text_font)
        form.addRow("Size", self.text_pt)
        self.text_numbers = QCheckBox("Page numbers")
        form.addRow(self.text_numbers)

        output, form = section("Output")
        self.bookmarks = QCheckBox("Bookmark per file")
        self.bookmarks.setChecked(True)
        form.addRow(self.bookmarks)

        self.compression = CompressionCard("Compression", include_off=True)
        self.cards = (images, text, output, self.compression.frame)

    def options(self):
        return engine.Options(
            image_size=self.image_size.currentData(),
            margin_mm=self.image_margin.value(),
            text_size=self.text_size.currentText(),
            text_margin_mm=self.text_margin.value(),
            text_font=self.text_font.currentFont().family(),
            text_pt=self.text_pt.value(),
            text_page_numbers=self.text_numbers.isChecked(),
            bookmarks=self.bookmarks.isChecked(),
        )
