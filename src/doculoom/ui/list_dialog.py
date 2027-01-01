"""The window that shows the lines of a password list before the passwords are set."""
from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout,
)

USE, NAME, PASSWORD, NOTE = range(4)
HIDDEN = "••••••"
ROW_HEIGHT = 32


class ListDialog(QDialog):
    """Lists every line with its file, password, and note. Lines without a note are ticked."""

    def __init__(self, parent, entries, unlisted):
        super().__init__(parent)
        self.entries = entries
        self.unlisted = unlisted
        self.setWindowTitle("Check the password list")
        self.resize(760, 460)
        self.lines = QTreeWidget()
        self.lines.setAccessibleName("Lines of the list")
        self.lines.setHeaderLabels(["", "File name", "Password", "Check"])
        self.lines.setRootIsDecorated(False)
        self.lines.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.lines.header().setSectionResizeMode(NOTE, QHeaderView.ResizeMode.Stretch)
        self.lines.setColumnWidth(USE, 40)
        self.lines.setColumnWidth(NAME, 210)
        self.lines.setColumnWidth(PASSWORD, 160)
        self.ticks = []
        for entry in entries:
            item = QTreeWidgetItem(["", entry.name, "", entry.note or "OK"])
            item.setToolTip(NAME, entry.name)
            item.setToolTip(NOTE, entry.note)
            item.setSizeHint(NAME, QSize(0, ROW_HEIGHT))
            item.setDisabled(not entry.usable)
            self.lines.addTopLevelItem(item)
            tick = QCheckBox()
            tick.setAccessibleName(f"Use the password for {entry.name}")
            tick.setChecked(entry.usable and not entry.note)
            tick.setEnabled(entry.usable)
            tick.toggled.connect(self._count)
            self.lines.setItemWidget(item, USE, tick)
            self.ticks.append(tick)
        advice = QLabel("Lines with a note may be wrong. Compare them with your list and tick the ones that are right.")
        advice.setWordWrap(True)
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        self.reveal = QCheckBox("Show passwords")
        self.tick_all = QPushButton("Tick all")
        cancel = QPushButton("Cancel")
        self.accept_button = QPushButton("Set passwords")
        self.accept_button.setObjectName("primary")

        buttons = QHBoxLayout()
        for widget in (self.reveal, self.tick_all):
            buttons.addWidget(widget)
        buttons.addStretch()
        for widget in (cancel, self.accept_button):
            buttons.addWidget(widget)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        for widget in (advice, self.lines, self.summary):
            layout.addWidget(widget)
        layout.addLayout(buttons)

        self._show_passwords(False)
        self._count()
        self.reveal.toggled.connect(self._show_passwords)
        self.tick_all.clicked.connect(self._tick_all)
        cancel.clicked.connect(self.reject)
        self.accept_button.clicked.connect(self.accept)

    def _show_passwords(self, shown):
        for row, entry in enumerate(self.entries):
            self.lines.topLevelItem(row).setText(PASSWORD, entry.password if shown or not entry.password else HIDDEN)

    def _tick_all(self):
        for tick in self.ticks:
            tick.setChecked(tick.isEnabled())

    def chosen(self):
        """Return the ticked lines."""
        return [entry for entry, tick in zip(self.entries, self.ticks) if tick.isChecked()]

    def _count(self, *_):
        count = len(self.chosen())
        text = f"{count} of {len(self.entries)} lines are ticked."
        if self.unlisted:
            text += f" {self.unlisted} file(s) in DocuLoom are not in this list and stay as they are."
        self.summary.setText(text)
        self.accept_button.setEnabled(bool(count))


def check_list(parent, entries, unlisted):
    """Show the lines of a list and return the ones whose passwords are to be set."""
    dialog = ListDialog(parent, entries, unlisted)
    return dialog.chosen() if dialog.exec() == QDialog.DialogCode.Accepted else []
