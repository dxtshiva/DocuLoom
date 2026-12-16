import ast
from pathlib import Path

SPEC = Path(__file__).resolve().parents[1] / "DocuLoom.spec"
NEEDED = (
    "pyside6/plugins/imageformats/qico.dll",
    "pyside6/plugins/imageformats/qjpeg.dll",
    "pyside6/plugins/imageformats/qgif.dll",
    "pyside6/plugins/imageformats/qtiff.dll",
    "pyside6/plugins/platforms/qwindows.dll",
    "pyside6/qt6svg.dll",
    "ghostscript/gswin64c.exe",
    "ghostscript/gsdll64.dll",
)


def dropped_fragments():
    for node in ast.parse(SPEC.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and node.targets[0].id == "DROP":
            return ast.literal_eval(node.value)
    raise AssertionError("DROP not found in the spec")


def test_build_keeps_the_files_the_app_loads():
    for name in NEEDED:
        assert not [fragment for fragment in dropped_fragments() if fragment in name], name
