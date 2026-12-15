"""Extract text from a PDF, preferring layout-preserving engines.

Order: pypdf (layout mode) -> pdftotext -layout (poppler) -> PyPDF2 plain.
"""
import io
import logging
import shutil
import subprocess
import tempfile

_logger = logging.getLogger(__name__)


def _pypdf_layout(data):
    import pypdf  # noqa: PLC0415
    reader = pypdf.PdfReader(io.BytesIO(data))
    return "\f".join(
        page.extract_text(extraction_mode="layout") or "" for page in reader.pages
    )


def _pdftotext(data):
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("pdftotext not installed")
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(data)
        tmp.flush()
        res = subprocess.run(
            [exe, "-layout", tmp.name, "-"],
            capture_output=True, check=True, timeout=120,
        )
    return res.stdout.decode("utf-8", errors="replace")


def _pypdf2_plain(data):
    try:
        import pypdf as lib  # noqa: PLC0415
    except ImportError:
        import PyPDF2 as lib  # noqa: PLC0415
    reader = lib.PdfReader(io.BytesIO(data))
    return "\f".join(page.extract_text() or "" for page in reader.pages)


def extract_text(data):
    """Return (text, engine_name). Raises if every engine fails."""
    errors = []
    for name, func in (
        ("pypdf-layout", _pypdf_layout),
        ("pdftotext", _pdftotext),
        ("plain", _pypdf2_plain),
    ):
        try:
            text = func(data)
            if text and text.strip():
                return text, name
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
            _logger.debug("PDF engine %s failed: %s", name, e)
    raise ValueError("Could not read text from PDF (%s)" % "; ".join(errors))
