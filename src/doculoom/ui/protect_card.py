"""Settings card for protecting the output with a password."""
from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit

from doculoom.ui.sections import section


def _password_box():
    box = QLineEdit()
    box.setEchoMode(QLineEdit.EchoMode.Password)
    box.setEnabled(False)
    return box


class ProtectCard:
    """Checkbox, password, and confirmation inside one card."""

    def __init__(self, note=""):
        self.frame, form = section("Protect output")
        self.enabled = QCheckBox("Require a password")
        self.password = _password_box()
        self.confirm = _password_box()
        form.addRow(self.enabled)
        form.addRow("Password", self.password)
        form.addRow("Confirm", self.confirm)
        if note:
            label = QLabel(note)
            label.setObjectName("muted")
            label.setWordWrap(True)
            form.addRow(label)
        for box in (self.password, self.confirm):
            self.enabled.toggled.connect(box.setEnabled)

    def _active(self):
        return self.enabled.isChecked() and self.frame.isEnabled()

    def problem(self):
        """Return why the password cannot be used, or an empty string."""
        if not self._active():
            return ""
        if not self.password.text():
            return "Enter a password for the output."
        if self.password.text() != self.confirm.text():
            return "The passwords do not match."
        return ""

    def value(self):
        """Return the output password, or an empty string when protection is off."""
        return self.password.text() if self._active() else ""
