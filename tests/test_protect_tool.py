import os

import pypdfium2 as pdfium
import pytest
from pypdf import PdfReader, PdfWriter

from doculoom import engine
from doculoom.engine import protect
from test_compress import form_pdf
from test_gui import make_pdf
from test_pageops import marked_pdf
from test_password import lock


def texts(reader):
    return [page.extract_text().strip() for page in reader.pages]


def unlocked(path, password):
    """Return a reader of the PDF, which must need the password and accept it."""
    reader = PdfReader(path)
    assert reader.is_encrypted and not reader.decrypt("") and not reader.decrypt("nope")
    assert reader.decrypt(password)
    return reader


def test_a_locked_copy_keeps_the_content_and_the_original(tmp_path):
    source = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C"], outline=True)
    before = source.read_bytes()
    out = tmp_path / "out"
    out.mkdir()
    saved = engine.protect_file(engine.Source(source, new_password="पासवर्ड-१२३"), out)
    assert saved == out / "a_protected.pdf"
    reader = unlocked(saved, "पासवर्ड-१२३")
    assert texts(reader) == ["A", "B", "C"]
    assert [item.title for item in reader.outline] == [item.title for item in PdfReader(source).outline]
    assert reader.trailer["/Encrypt"]["/R"] == 6
    assert source.read_bytes() == before
    assert engine.protect_file(engine.Source(source, new_password="x"), out).name == "a_protected (2).pdf"


def test_form_fields_stay_in_a_locked_copy(tmp_path):
    source = form_pdf(tmp_path / "a.pdf")
    saved = engine.protect_file(engine.Source(source, new_password="new"), tmp_path)
    assert set(unlocked(saved, "new").get_fields()) == {"name"}


@pytest.mark.parametrize("algorithm", ["AES-256", "AES-128", "RC4-128"])
def test_a_password_is_changed_and_removed(tmp_path, algorithm):
    marked_pdf(tmp_path / "plain.pdf", ["A"])
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "old", algorithm)
    changed = engine.protect_file(engine.Source(source, password="old", new_password="new"), tmp_path)
    assert not PdfReader(changed).decrypt("old") and not PdfReader(changed).decrypt("owner")
    assert texts(unlocked(changed, "new")) == ["A"]
    removed = engine.protect_file(engine.Source(source, password="old", new_password=""), tmp_path)
    assert removed.name == "a_unlocked.pdf"
    assert not PdfReader(removed).is_encrypted and texts(PdfReader(removed)) == ["A"]
    with pytest.raises(engine.PasswordError):
        engine.protect_file(engine.Source(source, password="wrong", new_password="new"), tmp_path)


def test_the_original_is_replaced_when_no_folder_is_given(tmp_path):
    source = marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    assert engine.protect_file(engine.Source(source, new_password="new"), None) == source
    assert texts(unlocked(source, "new")) == ["A", "B"]
    assert [path.name for path in tmp_path.iterdir()] == ["a.pdf"]


@pytest.mark.parametrize("fails", ["write", "check", "replace", "cancel"])
@pytest.mark.parametrize("replace", [True, False])
def test_a_failure_leaves_the_original_and_no_other_file(tmp_path, monkeypatch, fails, replace):
    source = marked_pdf(tmp_path / "a.pdf", ["A"])
    before = source.read_bytes()

    def broken(*args, **kwargs):
        raise OSError("broken")

    if fails == "write":
        monkeypatch.setattr(PdfWriter, "write", broken)
    elif fails == "check":
        monkeypatch.setattr(protect, "encrypt", lambda *given: None)
    elif fails == "replace":
        monkeypatch.setattr(os, "replace", broken)
    with pytest.raises((OSError, engine.ConversionError, engine.Cancelled)):
        engine.protect_file(engine.Source(source, new_password="new"), None if replace else tmp_path,
                            cancelled=lambda: fails == "cancel")
    assert source.read_bytes() == before
    assert [path.name for path in tmp_path.iterdir()] == ["a.pdf"]


def test_a_repaired_copy_does_not_replace_the_original(tmp_path):
    original, work = tmp_path / "a.pdf", tmp_path / "work.pdf"
    make_pdf(original, 1)
    make_pdf(work, 1)
    before = original.read_bytes()
    source = engine.Source(work, origin=original, new_password="new")
    with pytest.raises(engine.ConversionError, match="repaired"):
        engine.protect_file(source, None)
    assert original.read_bytes() == before
    assert engine.protect_file(source, tmp_path).name == "a_protected.pdf"


def test_new_passwords_are_not_shown_when_a_source_is_printed():
    assert "secret" not in repr(engine.Source("a.pdf", new_password="secret"))


def test_strong_passwords_are_long_random_and_easy_to_read():
    made = {engine.strong_password() for _ in range(200)}
    assert len(made) == 200
    assert all(len(password) == 16 and password.isascii() and password.isalnum() for password in made)
    assert not set("".join(made)) & set("0Oo1lI")


PRINT, EDIT, COPY, COMMENT, FORMS, READ_ALOUD, PAGES, PRINT_WELL = 4, 8, 16, 32, 256, 512, 1024, 2048


def allowed(path, password):
    """Return what a PDF reader allows after opening the file with this password."""
    document = pdfium.PdfDocument(path, password=password or None)
    try:
        return pdfium.raw.FPDF_GetDocPermissions(document.raw)
    finally:
        document.close()


@pytest.mark.parametrize("password", ["", "opens it"])
@pytest.mark.parametrize("limits, blocked", [
    ({"print"}, PRINT | PRINT_WELL),
    ({"copy"}, COPY),
    ({"edit"}, EDIT | COMMENT | PAGES),
    ({"edit", "forms"}, EDIT | COMMENT | PAGES | FORMS),
    ({"print", "copy", "edit", "forms"}, PRINT | PRINT_WELL | COPY | EDIT | COMMENT | PAGES | FORMS),
])
def test_limits_hold_until_the_owner_password_is_given(tmp_path, password, limits, blocked):
    every_right = PRINT | EDIT | COPY | COMMENT | FORMS | READ_ALOUD | PAGES | PRINT_WELL
    source = marked_pdf(tmp_path / "a.pdf", ["A"])
    saved = engine.protect_file(
        engine.Source(source, new_password=password, limits=frozenset(limits), owner_password="lifts them"), tmp_path)
    assert saved.name == "a_protected.pdf"
    assert allowed(saved, password) & every_right == every_right & ~blocked
    assert allowed(saved, "lifts them") & every_right == every_right
    reader = PdfReader(saved)
    assert reader.is_encrypted and bool(reader.decrypt("")) == (not password)
    assert reader.decrypt(password) and texts(reader) == ["A"]


@pytest.mark.parametrize("owner", ["", "opens it"])
def test_limits_need_an_owner_password_of_their_own(tmp_path, owner):
    source = marked_pdf(tmp_path / "a.pdf", ["A"])
    with pytest.raises(engine.ConversionError, match="owner password"):
        engine.protect_file(engine.Source(
            source, new_password="opens it", limits=frozenset({"print"}), owner_password=owner), tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["a.pdf"]


def test_nothing_is_saved_when_the_limits_are_missing_from_the_result(tmp_path, monkeypatch):
    source = marked_pdf(tmp_path / "a.pdf", ["A"])
    real = protect.encrypt
    monkeypatch.setattr(protect, "encrypt", lambda writer, password, owner=None, limits=(): real(writer, password, owner))
    with pytest.raises(engine.ConversionError, match="check"):
        engine.protect_file(engine.Source(
            source, new_password="opens it", limits=frozenset({"print"}), owner_password="lifts them"), tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["a.pdf"]
