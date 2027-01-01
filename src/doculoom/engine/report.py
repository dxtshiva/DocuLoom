"""What a conversion read from each page, for the result report and for marking doubtful text."""
from dataclasses import dataclass, field

LINE_DOUBT = 80
LINE_WEAK = 90
PAGE_DOUBT = 0.35
PAGE_WEAK = 0.65
PAGE_FEW = 100
SNIPPET = 70


@dataclass
class PageReading:
    """How one page was read.

    lines holds the (text, confidence out of 100, place) of each line or table cell read, numbers the (number, place)
    of those that two readings disagree on, and covered the places of the table cells under a drawing.
    """

    number: int = 0
    how: str = "text layer"
    languages: str = ""
    enlarged: bool = False
    formulas: bool = False
    lines: list = field(default_factory=list)
    tables: int = 0
    missed_table: bool = False
    covered: list = field(default_factory=list)
    numbers: list = field(default_factory=list)

    def share_below(self, limit):
        """Return the share of the page's text characters that lie in lines with confidence under the limit."""
        total = sum(len(text) for text, _, _ in self.lines)
        return sum(len(text) for text, sure, _ in self.lines if sure < limit) / total if total else 0.0

    def doubtful_share(self):
        return self.share_below(LINE_DOUBT)

    def flagged(self):
        """Return whether the page needs checking: much doubtful text, mostly unsure text, or hardly any text."""
        if self.how != "recognised" or not self.lines:
            return False
        return (self.share_below(LINE_DOUBT) > PAGE_DOUBT or self.share_below(LINE_WEAK) > PAGE_WEAK
                or sum(len(text) for text, _, _ in self.lines) < PAGE_FEW)


@dataclass
class Report:
    """The settings of a conversion and how each of its pages was read."""

    languages: str = ""
    forced: bool = False
    listed: str = ""
    pages: list = field(default_factory=list)
    header: list = field(default_factory=list)
    footer: list = field(default_factory=list)


def doubtful(confidence):
    return confidence < LINE_DOUBT


def _numbers(pages):
    return ", ".join(str(page.number) for page in pages)


def _snippet(text):
    text = " ".join(text.split())
    return text if len(text) <= SNIPPET else text[:SNIPPET - 1] + "…"


def checks(report):
    """Return the pages to check, and for each the doubtful lines as (place, text, confidence)."""
    return [(page, [(place, text, sure) for text, sure, place in page.lines if doubtful(sure)])
            for page in report.pages if page.flagged() or any(doubtful(line[1]) for line in page.lines)]


def text(report, name, when):
    """Return the text of the result report for the file name."""
    recognised = [page for page in report.pages if page.how == "recognised"]
    failed = [page for page in report.pages if page.how == "failed"]
    copied = len(report.pages) - len(recognised) - len(failed)
    flagged = [page for page in recognised if page.flagged()]
    pictured = [page for page in recognised if page.formulas]
    language = report.languages or "chosen from each page's script"
    lines = [
        "DocuLoom conversion report", "", f"File: {name}", f"Converted: {when:%Y-%m-%d %H:%M}", "",
        "Settings", f"  Text recognition language: {language}",
        f"  Recognition on every page: {'yes' if report.forced else 'no'}",
        *([f"  Pages always read from their picture: {report.listed}"] if report.listed else []), "",
        "Result", f"  Pages: {len(report.pages)}", f"  Read by text recognition: {len(recognised)}",
        f"  Copied from the text layer: {copied}",
    ]
    if failed:
        lines.append(f"  Text recognition failed on page {_numbers(failed)}")
    lines.append(f"  Pages to check: {_numbers(flagged) if flagged else 'none'}")
    lines.append(f"  Tables rebuilt from scans: {sum(page.tables for page in recognised)}")
    missed = [page for page in recognised if page.missed_table]
    if missed:
        lines.append(f"  A table may not have been rebuilt on page {_numbers(missed)}")
    for place, repeated in (("header", report.header), ("footer", report.footer)):
        lines += [f"  Moved to the {place}: {_snippet(line.text())}" + (" (# is the page number)" if line.start is not None else "")
                  for line in repeated]
    if pictured:
        lines.append(f"  Formulas kept as pictures on page {_numbers(pictured)}")
    lines += ["", "Pages read by text recognition", "  Page  Models        Doubtful text  Check"]
    for page in recognised:
        lines.append(f"  {page.number:<5} {page.languages:<13} {page.doubtful_share():<14.0%} {'check' if page.flagged() else ''}")
    if any(page.covered for page in recognised):
        lines += ["", "Table cells under a stamp or signature (kept as pictures in the cell; check their text)"]
        lines += [f"  Page {page.number}, {place}" for page in recognised for place in page.covered]
    if any(page.numbers for page in recognised):
        lines += ["", "Numbers to check (read twice with different results; highlighted in yellow in the Word file)"]
        for page in recognised:
            lines += [f"  Page {page.number}, {place}: {_snippet(number)}" for number, place in page.numbers]
    marked = [(page, found) for page, found in checks(report) if found]
    if marked:
        lines += ["", "Doubtful text (highlighted in yellow in the Word file; remove the highlight once checked)"]
        for page, found in marked:
            for place, snippet, sure in found:
                lines.append(f"  Page {page.number}, {place}: {_snippet(snippet)}  [{sure:.0f}]")
    return "\n".join(lines) + "\n"
