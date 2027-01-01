"""Questions asked before or after processing files."""
from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from doculoom import engine, palette


PASSWORD_BYTES = 127
SAFE_LENGTH = 12
LISTED_NAMES = 15


def format_size(size):
    """Return a byte count as bytes, KB, or MB."""
    if size >= 999_500:
        return f"{size / 1_000_000:.2f} MB"
    return f"{size} bytes" if size < 500 else f"{max(round(size / 1000), 1)} KB"


def password_hint(text):
    """Return a note when only the first part of a password is used, else an empty string."""
    if len(text.encode()) > PASSWORD_BYTES:
        return f"Only the first {PASSWORD_BYTES} bytes of a password are used."
    return ""


def weak_password_hint(text, file_names):
    """Return why a password is easy to guess, or a note about its length, or an empty string."""
    if not text:
        return ""
    if text.casefold() in {Path(name).stem.casefold() for name in file_names}:
        return "The file name is easy to guess."
    if text.isdigit():
        return "Only digits: easy to guess."
    if len(text) < SAFE_LENGTH:
        return f"Passwords under {SAFE_LENGTH} characters are easier to guess."
    return password_hint(text)


def named(files):
    """Return (name, reason) pairs as lines, with a count in place of the last ones of a long list."""
    lines = [f"{name}: {reason}" for name, reason in files[:LISTED_NAMES]]
    more = len(files) - LISTED_NAMES
    return "\n".join(lines + ([f"and {more} more"] if more > 0 else []))


def _confirm(parent, title, text, action):
    """Show a warning and return whether the action was chosen over Cancel."""
    box = QMessageBox(QMessageBox.Icon.Warning, title, text, parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    proceed = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole))
    box.exec()
    return box.clickedButton() is proceed


def confirm_replace_originals(parent, count, locked):
    """Warn that originals are replaced and return whether to go on. locked is how many of them get a password."""
    text = f"{count} original file(s) will be replaced. This cannot be undone."
    if locked:
        text += ("\n\nNo unlocked copy is kept. A forgotten password cannot be recovered, "
                 "and the content of the file is then lost.")
    return _confirm(parent, "Replace the originals?", text, "Replace")


def confirm_password_list(parent):
    """Warn that a saved password list is readable by anyone and return whether to save it."""
    return _confirm(parent, "Save the password list?",
                    "The list is a plain text file. Anyone who opens it can read every password in it.", "Save list")


def ask_replace(parent, path, reason):
    """Ask whether to replace an existing file and return whether to go on."""
    box = QMessageBox(QMessageBox.Icon.Question, "Replace file?", f"{reason}\n\n{path}", parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    replace = box.addButton("Replace", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is replace


def warn(parent, title, text):
    """Show a warning with an OK button."""
    QMessageBox.warning(parent, title, text)


def ask_repair(parent, names):
    """Ask which damaged or restricted PDFs to repair and return one flag per name."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Repair files")
    dialog.setMinimumWidth(460)
    message = QLabel("These PDFs are damaged or restricted. Repair creates a clean working copy; "
                     "your original files are not changed.")
    message.setWordWrap(True)
    boxes = [QCheckBox(name) for name in names]
    holder = QWidget()
    rows = QVBoxLayout(holder)
    for box in boxes:
        box.setChecked(True)
        rows.addWidget(box)
    rows.addStretch()
    scroll = QScrollArea()
    scroll.setWidget(holder)
    scroll.setWidgetResizable(True)
    scroll.setMaximumHeight(220)
    repair = QPushButton("Repair selected")
    repair.setObjectName("primary")
    later = QPushButton("Not now")
    repair.clicked.connect(dialog.accept)
    later.clicked.connect(dialog.reject)
    buttons = QHBoxLayout()
    buttons.addStretch()
    buttons.addWidget(later)
    buttons.addWidget(repair)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 22, 24, 20)
    layout.setSpacing(12)
    layout.addWidget(message)
    layout.addWidget(scroll)
    layout.addLayout(buttons)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    return [accepted and box.isChecked() for box in boxes]


class PasswordDialog(QDialog):
    """One password box per protected file. passwords holds each accepted password, else None."""

    _checked = Signal(int, str, bool)

    def __init__(self, parent, files):
        super().__init__(parent)
        self.setWindowTitle("Enter passwords")
        self.setMinimumWidth(460)
        self.files = files
        self.passwords = [None] * len(files)
        self.fields, self.errors = [], []
        self._borrowed = set()
        self._waiting = 0
        self._pool = QThreadPool.globalInstance()
        self._checked.connect(self._result)

        message = QLabel("These PDFs need a password to open. Passwords are kept only while DocuLoom is open.")
        message.setWordWrap(True)
        holder = QWidget()
        rows = QVBoxLayout(holder)
        rows.setSpacing(14)
        for name, _ in files:
            label = QLabel(name)
            label.setTextFormat(Qt.TextFormat.PlainText)
            field = QLineEdit()
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.setAccessibleName(f"Password for {name}")
            error = QLabel()
            block = QVBoxLayout()
            block.setSpacing(4)
            for widget in (label, field, error):
                block.addWidget(widget)
            rows.addLayout(block)
            self.fields.append(field)
            self.errors.append(error)
            field.textChanged.connect(lambda text, row=len(self.fields) - 1: self._typed(row, text))
        rows.addStretch()
        scroll = QScrollArea()
        scroll.setWidget(holder)
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(min(110 * len(files), 280))

        self.use_all = QCheckBox("Use for all files")
        self.reveal = QCheckBox("Show passwords")
        self.reveal.toggled.connect(self._reveal)
        skip = QPushButton("Skip for now")
        skip.setAutoDefault(False)
        skip.clicked.connect(self.reject)
        self.unlock_button = QPushButton("Unlock")
        self.unlock_button.setObjectName("primary")
        self.unlock_button.setDefault(True)
        self.unlock_button.clicked.connect(self._unlock)
        options = QHBoxLayout()
        options.addWidget(self.use_all)
        options.addWidget(self.reveal)
        options.addStretch()
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(skip)
        buttons.addWidget(self.unlock_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(message)
        layout.addWidget(scroll)
        layout.addLayout(options)
        layout.addLayout(buttons)
        if files:
            self.fields[0].setFocus()

    def _reveal(self, shown):
        mode = QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        for field in self.fields:
            field.setEchoMode(mode)

    def _typed(self, index, text):
        if self.passwords[index] is None:
            self._say(index, password_hint(text), "warn")

    def _say(self, index, text, level=None):
        label = self.errors[index]
        label.setText(text)
        if level:
            dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
            label.setStyleSheet(f"color: {palette.STATUS_COLOURS[level][1 if dark else 0]};")

    def _try(self, index, password):
        path = self.files[index][1]
        self._waiting += 1
        self.unlock_button.setEnabled(False)
        self._pool.start(lambda: self._answer(index, password, path))

    def _answer(self, index, password, path):
        accepted = engine.accepts_password(path, password)
        try:
            self._checked.emit(index, password, accepted)
        except RuntimeError:
            pass

    def _unlock(self):
        waiting = [index for index, known in enumerate(self.passwords) if known is None]
        if not any(self.fields[index].text() for index in waiting):
            for index in waiting:
                self._say(index, "Enter a password", "warn")
            return
        for index in waiting:
            if self.fields[index].text():
                self._say(index, "")
                self._try(index, self.fields[index].text())

    def _result(self, index, password, accepted):
        self._waiting -= 1
        if self.passwords[index] is None:
            if accepted:
                self.passwords[index] = password
                self.fields[index].setEnabled(False)
                self._say(index, "Unlocked", "ok")
                if self.use_all.isChecked():
                    for other, known in enumerate(self.passwords):
                        if known is None and not self.fields[other].text():
                            self._borrowed.add(other)
                            self._try(other, password)
            elif index in self._borrowed:
                self._borrowed.discard(index)
                self._say(index, "That password does not open this file", "warn")
            elif password == self.fields[index].text():
                self._say(index, "Wrong password", "error")
        if not self._waiting:
            self.unlock_button.setEnabled(True)
            if all(known is not None for known in self.passwords):
                self.accept()


def ask_passwords(parent, files):
    """Ask for the passwords of (name, path) pairs and return one password or None per file."""
    dialog = PasswordDialog(parent, files)
    dialog.exec()
    passwords = dialog.passwords
    dialog.deleteLater()
    return passwords


def confirm_risks(parent, signed, restricted):
    """Warn about signed and restricted files and return whether to continue."""
    lines = []
    if signed:
        lines.append(f"{len(signed)} file(s) are digitally signed. The result will not carry a valid signature:\n"
                     + "\n".join(signed))
    if restricted:
        lines.append(f"{len(restricted)} file(s) are restricted by their author. "
                     "The result will not keep those restrictions:\n" + "\n".join(restricted))
    if not lines:
        return True
    box = QMessageBox(QMessageBox.Icon.Warning, "Before you continue", "\n\n".join(lines), parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    proceed = box.addButton("Continue", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is proceed


def confirm_flatten(parent, names):
    """Warn that the form fields of these files become fixed text and return whether to continue."""
    box = QMessageBox(
        QMessageBox.Icon.Warning, "Before you continue",
        "The form fields in these files will become fixed text, so they can no longer be filled in:\n"
        + "\n".join(names), parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    proceed = box.addButton("Continue", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is proceed


def ask_continue(parent, files):
    """Ask whether to go on with stopped conversions. Return True to go on, False to start over, None to cancel.

    files holds the (name, pages already read) of each.
    """
    listed = "\n".join(f"{name}: {pages} page{'s' if pages != 1 else ''} already read" for name, pages in files)
    box = QMessageBox(QMessageBox.Icon.Question, "Continue?", f"A conversion was stopped before it was finished.\n{listed}", parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    go_on = box.addButton("Continue", QMessageBox.ButtonRole.AcceptRole)
    again = box.addButton("Start over", QMessageBox.ButtonRole.DestructiveRole)
    box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(go_on)
    box.exec()
    return True if box.clickedButton() is go_on else False if box.clickedButton() is again else None


def ask_keep(parent, name, size, target, discard_label="Discard"):
    """Ask whether to keep a result that is larger than the target."""
    box = QMessageBox(
        QMessageBox.Icon.Question, "Target size not reached",
        f"{name} could only be reduced to {format_size(size)}. Your target is {format_size(target)}.", parent=parent,
    )
    box.setTextFormat(Qt.TextFormat.PlainText)
    keep = box.addButton("Keep it", QMessageBox.ButtonRole.AcceptRole)
    box.addButton(discard_label, QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is keep
