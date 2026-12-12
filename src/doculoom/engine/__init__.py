"""Document conversion and merging."""
from doculoom.engine.kinds import (
    EXCEL_EXT, IMAGE_EXT, OFFICE_EXT, POWERPOINT_EXT, SUPPORTED_EXT, TEXT_EXT, WORD_EXT,
    Cancelled, ConversionError, MergeResult, Options, PasswordError, Source, classify,
)
from doculoom.engine.merge import merge
from doculoom.engine.pages import inspect, open_pdf, parse_pages

__all__ = [
    "EXCEL_EXT", "IMAGE_EXT", "OFFICE_EXT", "POWERPOINT_EXT", "SUPPORTED_EXT", "TEXT_EXT", "WORD_EXT",
    "Cancelled", "ConversionError", "MergeResult", "Options", "PasswordError", "Source",
    "classify", "inspect", "merge", "open_pdf", "parse_pages",
]
