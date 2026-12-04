"""Turns an uploaded file into text pages: [{"page": int | None, "text": str, "ocr": bool}, ...]

Supported without any extra system software:
  PDF (text + scanned pages via OCR), DOCX, PPTX, XLSX/XLSM, ODT/ODS/ODP, EPUB, EML, HTML, RTF,
  CSV/TSV, JSON/XML/YAML/Markdown/log/code files and any other plain text,
  images (PNG, JPG, WEBP, HEIC, GIF, BMP, TIFF ...) via OCR.

Needs LibreOffice installed on the server (see Dockerfile):
  legacy DOC/DOT/PPT/PPS/XLS/XLSB, WPS and other office formats.

Unknown extensions are sniffed: real file type from the first bytes, then "is it text?".
"""
import csv
import io
import itertools
import logging
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path

import pymupdf
from docx import Document as DocxDocument
from openpyxl import load_workbook

from app.core.config import settings
from app.services import ocr_service

logger = logging.getLogger(__name__)

MAX_FILE_SIZE = 20 * 1024 * 1024  # 20 MB
MAX_SHEET_ROWS = 50000

IMAGE_EXTENSIONS = ocr_service.IMAGE_EXTENSIONS

TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".rst", ".log", ".json", ".jsonl", ".ndjson", ".xml", ".svg",
    ".yaml", ".yml", ".ini", ".cfg", ".conf", ".toml", ".properties", ".tex", ".srt", ".vtt",
    ".py", ".js", ".mjs", ".ts", ".jsx", ".tsx", ".java", ".kt", ".c", ".h", ".cpp", ".hpp", ".cs",
    ".go", ".rs", ".rb", ".php", ".swift", ".dart", ".lua", ".pl", ".r", ".sql", ".sh", ".bat",
    ".ps1", ".css", ".scss", ".less", ".vue", ".svelte", ".gradle",
}
HTML_EXTENSIONS = {".html", ".htm", ".xhtml"}
CSV_EXTENSIONS = {".csv", ".tsv"}
EXCEL_EXTENSIONS = {".xlsx", ".xlsm", ".xltx", ".xltm"}
ODF_EXTENSIONS = {".odt", ".ods", ".odp", ".ott"}
# Converted with LibreOffice (to DOCX / PPTX / XLSX) and then read normally.
LEGACY_TO = {
    ".doc": "docx", ".dot": "docx", ".docm": "docx", ".dotx": "docx", ".wps": "docx", ".wpd": "docx",
    ".ppt": "pptx", ".pps": "pptx", ".pot": "pptx", ".ppsx": "pptx", ".pptm": "pptx", ".potx": "pptx",
    ".xls": "xlsx", ".xlt": "xlsx", ".xlsb": "xlsx",
}
BLOCKED_EXTENSIONS = {
    ".exe", ".dll", ".msi", ".so", ".dylib", ".apk", ".dmg", ".iso", ".scr", ".jar", ".class", ".pyc",
}


def is_blocked(ext: str) -> bool:
    return ext.lower() in BLOCKED_EXTENSIONS


# =========================================================
# SMALL HELPERS
# =========================================================

def _page(text, number=None, ocr=False, **extra):
    return {"page": number, "text": text or "", "ocr": ocr, **extra}


def _decode(data: bytes) -> str:
    """Bytes -> text for any common encoding."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        import chardet  # optional
        guess = chardet.detect(data[:50000]).get("encoding")
        if guess:
            return data.decode(guess, errors="replace")
    except ImportError:
        pass
    return data.decode("cp1252", errors="replace")


def _looks_like_text(data: bytes) -> bool:
    sample = data[:8192]
    if not sample:
        return False
    if b"\x00" in sample and not sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    text = _decode(sample)
    printable = sum(ch.isprintable() or ch in "\n\r\t" for ch in text)
    return printable / max(len(text), 1) > 0.90


def _prepare_image(data: bytes):
    """(bytes, mime) ready for OCR, or None if it is not a usable picture (tiny icons are skipped)."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as img:
            if img.width < 50 or img.height < 50:
                return None
            mime = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}.get((img.format or "").upper())
        return (data, mime) if mime else (ocr_service.to_png(data), "image/png")
    except Exception:
        return None


def _ocr_many(items: list[tuple[bytes, str]]) -> list[str]:
    """OCR several prepared images in parallel (a few at a time to respect API limits)."""
    if not items:
        return []
    workers = max(1, min(settings.ocr_workers, len(items)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda item: ocr_service.ocr_image(item[0], item[1]), items))


def _ocr_embedded(blobs: list[bytes]) -> list[str]:
    """OCR for pictures embedded in office files / emails. Returns the non-empty texts."""
    if not settings.ocr_enabled:
        return []
    prepared = [p for p in (_prepare_image(b) for b in blobs[: settings.ocr_max_images]) if p]
    return [t for t in _ocr_many(prepared) if t.strip()]


# =========================================================
# TEXT-LIKE FILES
# =========================================================

def extract_txt(file_path: Path):
    return [_page(_decode(file_path.read_bytes()))]


def extract_csv(file_path: Path):
    text = _decode(file_path.read_bytes())
    if file_path.suffix.lower() == ".tsv":
        dialect = csv.excel_tab
    else:
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
    rows = itertools.islice(csv.reader(io.StringIO(text, newline=""), dialect), MAX_SHEET_ROWS)
    return [_page("\n".join(" | ".join(row) for row in rows))]


class _HTMLText(HTMLParser):
    SKIP = {"script", "style", "noscript", "template"}
    BREAK = {"p", "div", "br", "li", "tr", "section", "article", "table", "ul", "ol", "blockquote",
             "h1", "h2", "h3", "h4", "h5", "h6", "pre", "header", "footer"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BREAK:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" | ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _html_to_text(raw: str) -> str:
    parser = _HTMLText()
    parser.feed(raw)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def extract_html(file_path: Path):
    return [_page(_html_to_text(_decode(file_path.read_bytes())))]


def _rtf_to_text(raw: str) -> str:
    try:
        from striprtf.striprtf import rtf_to_text
        return rtf_to_text(raw, errors="ignore")
    except ImportError:
        pass
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes.fromhex(m.group(1)).decode("cp1252", "replace"), raw)
    text = re.sub(r"\\par[d]?\b", "\n", text)
    text = re.sub(r"\{\\\*[^{}]*\}", "", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    return re.sub(r"[{}]", "", text).strip()


def extract_rtf(file_path: Path):
    return [_page(_rtf_to_text(_decode(file_path.read_bytes())))]


def extract_eml(file_path: Path):
    with file_path.open("rb") as fh:
        msg = BytesParser(policy=policy.default).parse(fh)

    lines = [f"{h}: {msg[h]}" for h in ("Subject", "From", "To", "Cc", "Date") if msg[h]]
    body = msg.get_body(preferencelist=("plain", "html"))
    if body is not None:
        content = body.get_content()
        lines += ["", _html_to_text(content) if body.get_content_type() == "text/html" else content]

    images = []
    for part in msg.iter_attachments():
        kind = part.get_content_type()
        if kind.startswith("image/"):
            images.append(part.get_payload(decode=True) or b"")
        elif kind.startswith("text/"):
            lines += ["", f"[Attachment: {part.get_filename() or 'text'}]", part.get_content()]

    pages = [_page("\n".join(str(x) for x in lines))]
    ocr_texts = _ocr_embedded(images)
    if ocr_texts:
        pages.append(_page("[Text found in attached images]\n" + "\n\n".join(ocr_texts), ocr=True))
    return pages


# =========================================================
# PDF (text pages + OCR for scanned pages)
# =========================================================

def extract_pdf(file_path: Path):
    pages, to_ocr = [], []  # to_ocr: (index in pages, png bytes)

    with pymupdf.open(file_path) as pdf:
        if pdf.needs_pass:
            raise ValueError("This PDF is password-protected. Remove the password and upload it again.")

        for number, page in enumerate(pdf, start=1):
            text = page.get_text("text") or ""
            entry = _page(text, number)
            pages.append(entry)

            if not settings.ocr_enabled:
                continue
            legacy = settings.ocr_legacy_nepali_fix and ocr_service.looks_like_legacy_nepali(text)
            if len(text.strip()) >= settings.ocr_min_chars and not legacy:
                continue
            if legacy:  # unreadable Preeti/Kantipur text layer: read the page image instead (replaces it)
                entry["legacy_font"] = True
            if len(to_ocr) >= settings.ocr_max_pages:
                entry["ocr_skipped"] = True
                continue
            try:  # render here: pymupdf objects must stay in this thread
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(settings.ocr_pdf_zoom, settings.ocr_pdf_zoom), alpha=False)
                to_ocr.append((len(pages) - 1, pixmap.tobytes("png")))
            except Exception:
                logger.exception("Could not render PDF page %s for OCR", number)

    results = _ocr_many([(png, "image/png") for _, png in to_ocr])
    for (index, _), ocr_text in zip(to_ocr, results):
        legacy = pages[index].pop("legacy_font", False)
        if ocr_text.strip():
            old = "" if legacy else pages[index]["text"].strip()
            pages[index]["text"] = (old + "\n" + ocr_text).strip()
            pages[index]["ocr"] = True
    for entry in pages:
        entry.pop("legacy_font", None)  # OCR was skipped or failed: keep the original text
    return pages


# =========================================================
# DOCX / PPTX / XLSX
# =========================================================

def extract_docx(file_path: Path):
    doc = DocxDocument(file_path)
    content = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            content.append(" | ".join(cell.text.strip() for cell in row.cells))

    blobs = []
    for rel in doc.part.rels.values():
        if "image" in rel.reltype and not rel.is_external:
            blobs.append(rel.target_part.blob)

    pages = [_page("\n".join(content))]
    ocr_texts = _ocr_embedded(blobs)
    if ocr_texts:
        pages.append(_page("[Text found in pictures]\n" + "\n\n".join(ocr_texts), ocr=True))
    return pages


def _pptx_shapes(shapes, lines, blobs):
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            _pptx_shapes(shape.shapes, lines, blobs)
            continue
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
            try:
                blobs.append(shape.image.blob)
            except Exception:
                pass
        if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
            lines.append(shape.text_frame.text)
        if getattr(shape, "has_table", False) and shape.has_table:
            for row in shape.table.rows:
                lines.append(" | ".join(cell.text.strip() for cell in row.cells))


def extract_pptx(file_path: Path):
    from pptx import Presentation

    prs = Presentation(str(file_path))
    pages, slide_blobs = [], []
    for number, slide in enumerate(prs.slides, start=1):
        lines, blobs = [], []
        _pptx_shapes(slide.shapes, lines, blobs)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"Notes: {notes}")
        pages.append(_page("\n".join(lines), number))
        slide_blobs.append(blobs)

    # OCR the pictures of each slide (capped overall)
    budget = settings.ocr_max_images
    for entry, blobs in zip(pages, slide_blobs):
        if budget <= 0:
            break
        chosen = blobs[:budget]
        budget -= len(chosen)
        texts = _ocr_embedded(chosen)
        if texts:
            entry["text"] = (entry["text"] + "\n" + "\n\n".join(texts)).strip()
            entry["ocr"] = True
    return pages


def extract_xlsx(file_path: Path):
    workbook = load_workbook(file_path, read_only=True, data_only=True)
    sheets = []
    try:
        for sheet in workbook.worksheets:
            rows = []
            for row in itertools.islice(sheet.iter_rows(values_only=True), MAX_SHEET_ROWS):
                rows.append(" | ".join("" if v is None else str(v) for v in row))
            sheets.append(_page(f"Sheet: {sheet.title}\n" + "\n".join(rows)))
    finally:
        workbook.close()
    return sheets


# =========================================================
# OPENDOCUMENT, EPUB
# =========================================================

_NS_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
_NS_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
_NS_DRAW = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"


def _odf_paragraphs(node) -> list[str]:
    out = []
    for el in node.iter():
        if el.tag in (_NS_TEXT + "p", _NS_TEXT + "h"):
            text = "".join(el.itertext()).strip()
            if text:
                out.append(text)
    return out


def extract_odf(file_path: Path):
    ext = file_path.suffix.lower()
    with zipfile.ZipFile(file_path) as archive:
        root = ET.fromstring(archive.read("content.xml"))

    if ext == ".ods":
        sheets = []
        for table in root.iter(_NS_TABLE + "table"):
            rows = []
            for row in table.iter(_NS_TABLE + "table-row"):
                cells = ["".join(c.itertext()).strip() for c in row.findall(_NS_TABLE + "table-cell")]
                if any(cells):
                    rows.append(" | ".join(cells))
            sheets.append(_page(f"Sheet: {table.get(_NS_TABLE + 'name', '')}\n" + "\n".join(rows)))
        return sheets

    if ext == ".odp":
        slides = root.iter(_NS_DRAW + "page")
        return [_page("\n".join(_odf_paragraphs(s)), n) for n, s in enumerate(slides, start=1)]

    return [_page("\n".join(_odf_paragraphs(root)))]


def extract_epub(file_path: Path):
    pages = []
    with zipfile.ZipFile(file_path) as archive:
        names = sorted(n for n in archive.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")))
        for name in names:
            text = _html_to_text(_decode(archive.read(name)))
            if text:
                pages.append(_page(text))
    return pages


# =========================================================
# IMAGES (OCR)
# =========================================================

def extract_image(file_path: Path):
    ext = file_path.suffix.lower()
    data = file_path.read_bytes()

    if ext in (".tif", ".tiff", ".gif"):  # may hold several pages / frames
        frames = ocr_service.tiff_frames(data, settings.ocr_max_pages)
        if len(frames) > 1:
            texts = _ocr_many([(f, "image/png") for f in frames])
            return [_page(t, n, ocr=bool(t.strip())) for n, t in enumerate(texts, start=1)]

    image_bytes, mime = ocr_service.normalise_image(data, ext)
    text = ocr_service.ocr_image(image_bytes, mime, describe=True)
    return [_page(text, ocr=bool(text.strip()))]


# =========================================================
# LIBREOFFICE (legacy and exotic formats)
# =========================================================

def _libreoffice_exe() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def _convert_with_libreoffice(file_path: Path, target: str) -> Path:
    exe = _libreoffice_exe()
    if not exe:
        raise ValueError(
            f"{file_path.suffix or 'This'} files need LibreOffice on the server, and it is not installed. "
            "Save the file as DOCX, PPTX, XLSX or PDF and upload that instead."
        )
    out_dir = file_path.parent / "converted"
    out_dir.mkdir(exist_ok=True)
    profile = (file_path.parent / "lo_profile").resolve().as_uri()
    try:
        subprocess.run(
            [exe, f"-env:UserInstallation={profile}", "--headless", "--convert-to", target,
             "--outdir", str(out_dir), str(file_path)],
            check=True, capture_output=True, timeout=settings.convert_timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Converting this file took too long.") from exc
    except subprocess.CalledProcessError as exc:
        logger.error("LibreOffice failed: %s", (exc.stderr or b"")[-500:])
        raise ValueError("This file could not be converted.") from exc

    converted = out_dir / f"{file_path.stem}.{target}"
    if not converted.exists():
        raise ValueError("This file could not be converted.")
    return converted


# =========================================================
# ROUTER
# =========================================================

_EXTRACTORS = {
    ".pdf": extract_pdf,
    ".docx": extract_docx,
    ".pptx": extract_pptx,
    ".epub": extract_epub,
    ".eml": extract_eml,
    ".rtf": extract_rtf,
}
for _ext in EXCEL_EXTENSIONS:
    _EXTRACTORS[_ext] = extract_xlsx
for _ext in ODF_EXTENSIONS:
    _EXTRACTORS[_ext] = extract_odf
for _ext in CSV_EXTENSIONS:
    _EXTRACTORS[_ext] = extract_csv
for _ext in HTML_EXTENSIONS:
    _EXTRACTORS[_ext] = extract_html
for _ext in TEXT_EXTENSIONS:
    _EXTRACTORS[_ext] = extract_txt
for _ext in IMAGE_EXTENSIONS:
    _EXTRACTORS[_ext] = extract_image


def sniff_extension(file_path: Path) -> str | None:
    """Real type from the first bytes, for files with a missing or unknown extension."""
    head = file_path.read_bytes()[:16]
    if head.startswith(b"%PDF"):
        return ".pdf"
    if head.startswith(b"\x89PNG"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[:4] == b"GIF8":
        return ".gif"
    if head[:2] == b"BM":
        return ".bmp"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return ".tiff"
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"mif1", b"msf1"):
        return ".heic"
    if head.startswith(b"{\\rtf"):
        return ".rtf"
    if head.startswith(b"PK"):
        try:
            with zipfile.ZipFile(file_path) as archive:
                names = archive.namelist()
                if "mimetype" in names:
                    mimetype = archive.read("mimetype").decode(errors="ignore")
                    if "epub" in mimetype:
                        return ".epub"
                    if mimetype.endswith("text"):
                        return ".odt"
                    if mimetype.endswith("spreadsheet"):
                        return ".ods"
                    if mimetype.endswith("presentation"):
                        return ".odp"
                if any(n.startswith("word/") for n in names):
                    return ".docx"
                if any(n.startswith("ppt/") for n in names):
                    return ".pptx"
                if any(n.startswith("xl/") for n in names):
                    return ".xlsx"
        except zipfile.BadZipFile:
            pass
    return None


def extract_document(file_path: Path):
    """Pages of text from any file. Raises ValueError (with a user-safe message) if unreadable."""
    ext = file_path.suffix.lower()

    if ext in LEGACY_TO:
        target = LEGACY_TO[ext]
        converted = _convert_with_libreoffice(file_path, target)
        return _EXTRACTORS[f".{target}"](converted)

    extractor = _EXTRACTORS.get(ext)
    if extractor:
        return extractor(file_path)

    # Unknown or missing extension: detect by content.
    real = sniff_extension(file_path)
    if real:
        renamed = file_path.with_name(f"{file_path.stem}{real}")
        file_path.rename(renamed)
        return extract_document(renamed)
    if _looks_like_text(file_path.read_bytes()):
        return extract_txt(file_path)
    if file_path.read_bytes()[:4] == b"\xd0\xcf\x11\xe0":  # old binary Office file with a wrong/missing extension
        converted = _convert_with_libreoffice(file_path, "pdf")
        return extract_pdf(converted)
    raise ValueError("Unsupported file type: this format cannot be read.")