"""Document conversion and merging."""
from doculoom.engine.kinds import (
    EXCEL_EXT, IMAGE_EXT, OFFICE_EXT, OOXML_EXT, POWERPOINT_EXT, SUPPORTED_EXT, TEXT_EXT, WORD_EXT,
    Cancelled, Compression, CompressResult, ConversionError, MergeResult, Options, PageSettings, PasswordError, Source,
    classify, describe_error,
)
from doculoom.engine.compress import compress_file, compress_output, keep, replace_output
from doculoom.engine.convert import convert_file, targets, why_not
from doculoom.engine.ghostscript import looks_damaged, render_first_page, repair_pdf
from doculoom.engine.merge import merge, to_pdf
from doculoom.engine.pageops import OPERATIONS, pages_file, spec_problem
from doculoom.engine.text import encoding_of as text_encoding
from doculoom.engine.pages import accepts_password, inspect, open_pdf, parse_pages, pdf_features
from doculoom.engine.password_list import match_list, read_list, write_list
from doculoom.engine.protect import protect_file, save_output, strong_password

__all__ = [
    "EXCEL_EXT", "IMAGE_EXT", "OFFICE_EXT", "OOXML_EXT", "POWERPOINT_EXT", "SUPPORTED_EXT", "TEXT_EXT", "WORD_EXT",
    "Cancelled", "Compression", "CompressResult", "ConversionError", "MergeResult", "OPERATIONS", "Options", "PageSettings",
    "PasswordError", "Source", "pages_file", "spec_problem", "to_pdf",
    "accepts_password", "classify", "describe_error", "text_encoding", "compress_file", "compress_output", "convert_file", "targets", "why_not", "inspect", "keep", "looks_damaged", "merge", "open_pdf", "parse_pages",
    "pdf_features", "protect_file", "render_first_page", "repair_pdf", "replace_output", "save_output", "strong_password",
    "match_list", "read_list", "write_list",
]
