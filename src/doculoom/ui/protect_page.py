"""The Protect page."""
from collections import Counter
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QFileDialog, QLabel, QLineEdit, QPushButton

from doculoom import engine
from doculoom.ui import list_dialog, prompts
from doculoom.ui.merge_page import FilePage
from doculoom.ui.progress_dialog import ProgressDialog, Summary
from doculoom.ui.sections import section
from doculoom.ui.workers import ProtectWorker

LIST_NAME = "passwords.txt"
BLANK_LIST_NAME = "passwords to fill in.xlsx"
LIST_HELP = "Anyone who opens a filled-in list can read the passwords."
SHOW, HIDE = "Show passwords", "Hide passwords"
OWNER = "Owner password, lifts the limits"


def _muted(text=""):
    label = QLabel(text)
    label.setObjectName("muted")
    label.setWordWrap(True)
    return label


class ProtectPage(FilePage):
    mode = "protect"
    action = "Protect"
    protect_note = None
    accepted = {".pdf"}

    def __init__(self):
        card, form = section("Password")
        self.heading = card.findChild(QLabel, "heading")
        self.password, self.confirm_password = QLineEdit(), QLineEdit()
        self.hint = _muted()
        self.reveal = QCheckBox(SHOW)
        self.make_strong = QPushButton("Make a strong password")
        self.set_selected = QPushButton("Set for selected files")
        self.set_selected.setObjectName("primary")
        self.set_all = QPushButton("Set for all files")
        self.strong_each = QPushButton("Strong password for each")
        self.strong_each.setToolTip("Gives every selected file its own random password, or every file when none is selected")
        self.remove_password = QPushButton("Remove password")
        self.remove_password.setToolTip("Saves the selected files without the password they were opened with")
        form.addRow("Password", self.password)
        form.addRow("Confirm", self.confirm_password)
        for widget in (self.hint, self.reveal, self.make_strong, self.set_selected, self.set_all, self.strong_each,
                       self.remove_password):
            form.addRow(widget)

        lists, form = section("Passwords from a list")
        self.make_list = QPushButton("Make a list to fill in…")
        self.make_list.setToolTip("Saves an Excel list with the names of these files and an empty password column")
        self.load_list = QPushButton("Load a list…")
        self.load_list.setToolTip("An Excel or CSV list with the file name in the first column and the password in the second")
        self.list_note = _muted(LIST_HELP)
        for widget in (self.make_list, self.load_list, self.list_note):
            form.addRow(widget)

        limits, form = section("Limits")
        self.limits_heading = limits.findChild(QLabel, "heading")
        self.block_print = QCheckBox("Block printing")
        self.block_copy = QCheckBox("Block copying")
        self.block_edit = QCheckBox("Block editing")
        self.allow_forms = QCheckBox("Still allow filling in forms")
        self.allow_forms.setEnabled(False)
        self.limit_selected = QPushButton("Set limits for selected files")
        self.limit_selected.setToolTip("With no box ticked, the limits are taken away")
        self.limit_all = QPushButton("Set limits for all files")
        self.limits_only = QPushButton("Only limits, no password")
        self.limits_only.setToolTip("The selected files open without a password, but with these limits")
        for widget in (self.block_print, self.block_copy, self.block_edit, self.allow_forms,
                       _muted("Some programs ignore limits. Only a password keeps people out."),
                       self.limit_selected, self.limit_all, self.limits_only):
            form.addRow(widget)

        saving, form = section("Saving")
        self.replace = QCheckBox("Replace the originals")
        form.addRow(self.replace)
        form.addRow(_muted("When off, new copies are saved in a folder you choose."))
        super().__init__([card, lists, limits, saving])

        self._show_typed(False)
        self._selection_changed()
        self.reveal.toggled.connect(self._show_typed)
        self.password.textChanged.connect(self._show_hint)
        self.files.tree.itemSelectionChanged.connect(self._selection_changed)
        self.make_strong.clicked.connect(self._make_strong)
        self.set_selected.clicked.connect(lambda: self._set_typed(self.files.password_rows(selected_only=True)))
        self.set_all.clicked.connect(lambda: self._set_typed(self.files.password_rows()))
        self.strong_each.clicked.connect(self._strong_for_each)
        self.remove_password.clicked.connect(self._remove)
        self.make_list.clicked.connect(self._make_list)
        self.load_list.clicked.connect(self._load_list)
        self.block_edit.toggled.connect(self.allow_forms.setEnabled)
        self.limit_selected.clicked.connect(lambda: self._set_limits(self.files.password_rows(selected_only=True)))
        self.limit_all.clicked.connect(lambda: self._set_limits(self.files.password_rows()))
        self.limits_only.clicked.connect(self._limit_without_password)

    def ready(self, usable):
        return self.files.count() - len(self.files.without_password())

    def _show_typed(self, shown):
        for box in (self.password, self.confirm_password):
            box.setEchoMode(QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password)

    def _selection_changed(self):
        count = len(self.files.password_rows(selected_only=True))
        chosen = f" for {count} selected file{'s' if count != 1 else ''}" if count else ""
        self.heading.setText(f"Password{chosen}")
        self.limits_heading.setText(f"Limits{chosen}")
        self._show_hint()

    def _show_hint(self, *_):
        items = self.files.password_rows(selected_only=True) or self.files.password_rows()
        self.hint.setText(prompts.weak_password_hint(self.password.text(), [item.text(0) for item in items]))
        self.hint.setVisible(bool(self.hint.text()))

    def _make_strong(self):
        password = engine.strong_password()
        for box in (self.password, self.confirm_password):
            box.setText(password)

    def _set_typed(self, items):
        """Give the typed password to the rows, then empty the boxes for the next one."""
        password, problem = self.password.text(), ""
        if not items:
            problem = "Select the files first." if self.files.count() else "Add files first."
        elif not password.strip():
            problem = "Enter a password."
        elif password != self.confirm_password.text():
            problem = "The passwords do not match."
        if problem:
            prompts.warn(self, "Protect", problem)
            return
        self.files.give_passwords(items, lambda: password)
        self.password.clear()
        self.confirm_password.clear()

    def _strong_for_each(self):
        self.files.give_passwords(
            self.files.password_rows(selected_only=True) or self.files.password_rows(), engine.strong_password)

    def _remove(self):
        items = [item for item in self.files.password_rows(selected_only=True) if self.files.opened_with_password(item)]
        if items:
            self.files.give_passwords(items, str)
        else:
            prompts.warn(self, "Protect", "Select files that were opened with a password.")

    def _make_list(self):
        """Save an Excel list with the names of the listed files and room for their passwords."""
        names = [item.text(0) for item in self.files.password_rows()]
        if not names:
            prompts.warn(self, "Protect", "Add files first.")
            return
        name, _ = QFileDialog.getSaveFileName(
            self, "Save list to fill in", str(self.last_dir / BLANK_LIST_NAME), "Excel list (*.xlsx)")
        if not name:
            return
        try:
            engine.write_list(name, names)
        except OSError as exc:
            prompts.warn(self, "Protect", engine.describe_error(exc, Path(name).parent, "The list could not be saved"))
            return
        self.list_note.setText(f"Saved {Path(name).name}. Fill in the Password column in Excel, save it, and load it here. "
                               + LIST_HELP)

    def _load_list(self):
        """Read a list, show its lines, and give the files the passwords of the ticked ones."""
        items = self.files.password_rows()
        if not items:
            prompts.warn(self, "Protect", "Add files first.")
            return
        name, _ = QFileDialog.getOpenFileName(self, "Load a password list", str(self.last_dir), "Password lists (*.xlsx *.csv)")
        if not name:
            return
        try:
            entries = engine.read_list(name)
        except Exception as exc:
            prompts.warn(self, "Protect", engine.describe_error(exc, Path(name).parent, "The list could not be read"))
            return
        if not entries:
            prompts.warn(self, "Protect", "This list has no lines.")
            return
        unlisted = engine.match_list(entries, [item.text(0) for item in items])
        chosen = list_dialog.check_list(self, entries, unlisted)
        passwords = iter([entry.password for entry in chosen])
        self.files.give_passwords([items[entry.row] for entry in chosen], lambda: next(passwords))

    def _ticked_limits(self):
        limits = {limit for limit, box in (("print", self.block_print), ("copy", self.block_copy), ("edit", self.block_edit))
                  if box.isChecked()}
        return limits | {"forms"} if "edit" in limits and not self.allow_forms.isChecked() else limits

    def _set_limits(self, items):
        """Give the ticked limits to the rows and return whether there were any rows."""
        if items:
            self.files.give_limits(items, self._ticked_limits())
        else:
            prompts.warn(self, "Protect", "Select the files first." if self.files.count() else "Add files first.")
        return bool(items)

    def _limit_without_password(self):
        items = self.files.password_rows(selected_only=True)
        if items and not self._ticked_limits():
            prompts.warn(self, "Protect", "Tick at least one limit.")
        elif self._set_limits(items):
            self.files.give_passwords(items, str)

    def confirm(self):
        missing = self.files.without_password()
        if missing:
            prompts.warn(self, "Protect", "Nothing was protected. Set a password for these files or remove them from "
                                          f"the list:\n\n{prompts.named(missing)}")
            return False
        signed, restricted = self.files.risks()
        if not prompts.confirm_risks(self, signed, restricted):
            return False
        if not self.replace.isChecked():
            return True
        sources = self.files.sources()
        listed = Counter((source.origin or source.path).resolve() for source in sources)
        kept = [(path.name, "listed more than once") for path, count in listed.items() if count > 1]
        kept += [(name, "damaged, so the result may not be complete") for name in self.files.damaged()]
        if kept:
            prompts.warn(self, "Protect", "These originals cannot be replaced. Turn off Replace the originals to save "
                                          f"copies instead:\n\n{prompts.named(kept)}")
            return False
        return prompts.confirm_replace_originals(self, len(sources), sum(bool(source.new_password) for source in sources))

    def start(self):
        if not self.confirm():
            return
        folder = None
        if not self.replace.isChecked():
            chosen = QFileDialog.getExistingDirectory(self, "Save protected files in", str(self.last_dir))
            if not chosen:
                return
            folder = self.last_dir = Path(chosen)
        self.protect_dialog(folder).exec()

    def protect_dialog(self, out_dir):
        """Return the progress popup that protects the listed files, in out_dir or, when it is None, in their place."""
        entries = self.files.entries()
        given = dict(entries)
        owner = engine.strong_password() if any(source.limits for source in given.values()) else ""
        for source in given.values():
            source.owner_password = owner if source.limits else ""

        def summarize(outcome, dialog):
            details, saved, locked = [], [], []
            for key, name, paths, _, reason in outcome.items:
                if reason:
                    self.files.set_outcome(key, reason, "error")
                    details.append(f"{name}: {reason}")
                    continue
                saved += paths
                password, limits = given[key].new_password, given[key].limits
                if password or limits:
                    locked.append((paths[0].name, password, given[key].owner_password))
                if out_dir is None:
                    self.files.replaced(key)
                self.files.set_outcome(key, "Locked" if password else "Limits set" if limits else "Password removed", "ok")
            message = "No files were saved."
            if saved:
                where = f"in {out_dir.name}" if out_dir else "in place of the originals"
                message = f"Saved {len(saved)} of {len(outcome.items)} file(s) {where}."
                if out_dir and locked:
                    message += " Your original files are unchanged; only the new copies are protected."
            title = "Cancelled" if outcome.cancelled else "Protect complete" if saved else "Nothing was saved"
            if outcome.cancelled:
                message += f" {outcome.total - len(outcome.items)} file(s) were not processed."
            actions = []
            if locked:
                actions = [(SHOW, lambda popup, button: self._toggle_passwords(popup, button, locked, details)),
                           ("Save list…", lambda popup, button: self._save_list(popup, locked, saved[0].parent))]
            return Summary(title, message, details, reveal=(out_dir or saved[0]) if saved else None, actions=actions)

        return ProgressDialog(self, ProtectWorker(entries, out_dir), summarize, "Protect")

    @staticmethod
    def _toggle_passwords(popup, button, locked, details):
        """Show each locked file with its password in the result window, or hide them again."""
        showing = button.text() == SHOW
        lines = [f"{name}: {password or 'no password'}" for name, password, _ in locked]
        lines += [f"{OWNER}: {owner}" for owner in sorted({owner for *_, owner in locked if owner})]
        lines = lines + details if showing else details
        popup.details.setPlainText("\n".join(lines))
        popup.details.setVisible(bool(lines))
        button.setText(HIDE if showing else SHOW)

    @staticmethod
    def _save_list(popup, locked, folder):
        """Save the locked files with their passwords as a text file, after a warning.

        With limits there is a heading and a third column for the owner password.
        """
        if not prompts.confirm_password_list(popup):
            return
        name, _ = QFileDialog.getSaveFileName(popup, "Save password list", str(folder / LIST_NAME), "Text file (*.txt)")
        if not name:
            return
        rows = [(file, password) for file, password, _ in locked]
        if any(owner for *_, owner in locked):
            rows = [("File", "Password", OWNER), *locked]
        lines = ["\t".join(row) + "\r\n" for row in rows]
        try:
            Path(name).write_bytes("".join(lines).encode("utf-8-sig"))
        except OSError as exc:
            prompts.warn(popup, "Save password list", engine.describe_error(exc, Path(name).parent, "The list could not be saved"))
