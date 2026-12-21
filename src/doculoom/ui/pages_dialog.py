"""The small window for choosing which pages of a file to use."""
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

SYNTAX = ("Type page numbers and ranges separated by commas, for example 1-3,5,8-. "
          "A missing first page means page 1 and a missing last page means the last page. "
          "You can also type odd, even, and last, as in 2-last. Leave it empty for every page.")


class PagesDialog(QDialog):
    """Page count, syntax, and a box that explains an invalid range as it is typed."""

    def __init__(self, parent, name, total, spec, check):
        super().__init__(parent)
        self.check = check
        self.setWindowTitle("Choose pages")
        self.setMinimumWidth(440)
        heading = QLabel(name)
        heading.setObjectName("heading")
        count = QLabel(f"This file has {total} page{'s' if total != 1 else ''}.")
        self.edit = QLineEdit(spec)
        self.edit.setPlaceholderText("All pages")
        syntax = QLabel(SYNTAX)
        syntax.setObjectName("muted")
        syntax.setWordWrap(True)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setObjectName("error")
        self.ok = QPushButton("OK")
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        cancel = QPushButton("Cancel")
        self.ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)
        for widget in (heading, count, self.edit, syntax, self.error):
            layout.addWidget(widget)
        layout.addLayout(buttons)
        self.edit.textChanged.connect(self._validate)
        self._validate(spec)

    def _validate(self, text):
        problem = self.check(text.strip())
        self.error.setText(problem)
        self.error.setVisible(bool(problem))
        self.ok.setEnabled(not problem)


def ask_pages(parent, name, total, spec, check):
    """Ask which pages to use and return the text typed, "" for every page, or None when cancelled."""
    dialog = PagesDialog(parent, name, total, spec, check)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    text = dialog.edit.text().strip()
    dialog.deleteLater()
    return text if accepted else None
