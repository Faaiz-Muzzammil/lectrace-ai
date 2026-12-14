"""Turn uploaded teaching material into citable units.

A unit is the smallest thing a citation can point at: one slide, one page,
one transcript segment, or one headed section of a document. Units keep their
real-world position so the audit can say "Lecture 6 · Slide 14".
"""

from __future__ import annotations

import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

# PowerPoint and Word variants share one zip format: macro-enabled files, shows and
# templates are read exactly like .pptx and .docx.
PPTX_LIKE = {".pptx", ".pptm", ".ppsx", ".ppsm", ".potx", ".potm"}
DOCX_LIKE = {".docx", ".docm", ".dotx", ".dotm"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
# Lecture recordings. They are not parsed here: the AI model transcribes them (see
# ingest/media.py), unless the teacher attaches the transcript, which is then the text.
VIDEO_MIME = {
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mov", ".webm": "video/webm",
    ".mpeg": "video/mpeg", ".mpg": "video/mpeg", ".avi": "video/avi", ".wmv": "video/wmv",
    ".3gp": "video/3gpp", ".flv": "video/x-flv",
}
AUDIO_MIME = {
    ".mp3": "audio/mp3", ".m4a": "audio/m4a", ".wav": "audio/wav", ".aac": "audio/aac",
    ".ogg": "audio/ogg", ".flac": "audio/flac", ".opus": "audio/opus",
}
MEDIA_EXT = set(VIDEO_MIME) | set(AUDIO_MIME)
# A transcript the teacher attaches to a recording.
TRANSCRIPT_EXT = {".vtt", ".srt", ".txt", ".md"}
ALLOWED_LECTURE_EXT = PPTX_LIKE | DOCX_LIKE | IMAGE_EXT | MEDIA_EXT | {".pdf", ".txt", ".md", ".vtt", ".srt"}
ALLOWED_PAPER_EXT = DOCX_LIKE | {".pdf", ".txt", ".md"}
# Formats that cannot be read here, and what to save them as.
LEGACY_EXT = {
    ".ppt": ".pptx", ".pps": ".pptx", ".pot": ".pptx", ".odp": ".pptx", ".key": ".pptx or .pdf",
    ".doc": ".docx", ".dot": ".docx", ".odt": ".docx", ".rtf": ".docx", ".pages": ".docx or .pdf",
}

MIN_PAGE_CHARS = 20  # below this a PDF page is probably an image scan
PDF_DIAGRAM_PATHS = 25  # more vector paths than this on a page suggests a drawn diagram
MAX_RENDERED_PAGES = 80
# Office files are zip archives. A crafted one can declare gigabytes of content in a few
# megabytes, which would exhaust memory when opened. Real decks and documents hold mostly
# pictures and media, which do not compress, so their unpacked size stays close to the file's.
MAX_ZIP_ENTRIES = 20_000
MAX_ZIP_UNPACKED = 2 * 1024**3
MAX_ZIP_RATIO = 100  # checked once the unpacked size passes ZIP_RATIO_FLOOR
ZIP_RATIO_FLOOR = 64 * 1024**2
MAX_PDF_PAGES = 3000


class ParseError(Exception):
    """The file could not be read as the type its extension claims."""


@dataclass
class Unit:
    no: int
    kind: str  # slide | page | segment | section
    locator: str  # human label: "Slide 14", "Page 3", "12:30-13:45", "Section 2"
    title: str
    text: str
    # Pictures to be read by the model at ingest: (mime type, bytes). A rendered
    # PDF page counts as one picture.
    images: list[tuple[str, bytes]] = field(default_factory=list)
    # Seconds from the start of the recording, for transcript segments that carry times.
    start: int | None = None
    end: int | None = None


@dataclass
class ParsedDoc:
    units: list[Unit]
    parser: str
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # neutral facts for the teacher, not problems
    scanned: list[int] = field(default_factory=list)  # pages with little or no selectable text

    @property
    def image_count(self) -> int:
        return sum(len(u.images) for u in self.units)

    @property
    def char_count(self) -> int:
        return sum(len(u.text) for u in self.units)


# --------------------------------------------------------------------------- text hygiene

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SPACES = re.compile(r"[ \t  -​  　]+")


def clean_text(text: str) -> str:
    """Normalise whitespace without touching meaning.

    NFC rather than NFKC on purpose: NFKC would rewrite "O(n²)" as "O(n2)".
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0b", "\n")
    text = _CTRL.sub("", text)
    lines = [_SPACES.sub(" ", ln).strip() for ln in text.split("\n")]
    out: list[str] = []
    blank = False
    for ln in lines:
        if not ln:
            if out and not blank:
                out.append("")
            blank = True
        else:
            out.append(ln)
            blank = False
    return "\n".join(out).strip()


# --------------------------------------------------------------------------- file sniffing


def sniff(path: Path) -> None:
    """Reject files whose bytes do not match their extension."""
    ext = path.suffix.lower()
    try:
        with path.open("rb") as fh:
            head = fh.read(8)
    except OSError as e:  # pragma: no cover - filesystem failure
        raise ParseError(f"Could not read the file: {e}") from e

    if len(head) == 0:
        raise ParseError("The file is empty.")

    if ext in PPTX_LIKE | DOCX_LIKE:
        family = ".pptx" if ext in PPTX_LIKE else ".docx"
        if not head.startswith(b"PK"):
            if head.startswith(b"\xd0\xcf\x11\xe0"):  # the old binary Office format under a new name
                raise ParseError(f"This is an old-format Office file renamed to {ext}. Open it and save it as {family}.")
            raise ParseError(f"This is not a valid {ext} file.")
        try:
            with zipfile.ZipFile(path) as zf:
                infos = zf.infolist()
        except zipfile.BadZipFile as e:
            raise ParseError(f"The {ext} file is corrupted and could not be opened.") from e
        check_zip_size(infos, path.stat().st_size, ext)
        names = {i.filename for i in infos}
        marker = "ppt/presentation.xml" if family == ".pptx" else "word/document.xml"
        if marker not in names:
            raise ParseError(f"The file has a {ext} extension but is a different kind of document.")
    elif ext in IMAGE_EXT:
        signatures = (b"\x89PNG", b"\xff\xd8\xff", b"RIFF")
        if not head.startswith(signatures):
            raise ParseError("This is not a valid PNG, JPEG or WebP picture.")
    elif ext == ".pdf":
        if not head.startswith(b"%PDF"):
            raise ParseError("This is not a valid PDF file.")
    elif ext in MEDIA_EXT:
        with path.open("rb") as fh:
            sample = fh.read(512)
        if sample.lstrip()[:1] in (b"<", b"{") or sample.startswith((b"%PDF", b"PK")):
            raise ParseError(f"This is not a {ext} recording. It looks like a document under a different name.")
    else:
        with path.open("rb") as fh:
            sample = fh.read(4096)
        if b"\x00" in sample:
            raise ParseError("This looks like a binary file, not text.")


def check_zip_size(infos: list[zipfile.ZipInfo], packed: int, ext: str) -> None:
    """Refuse an archive whose declared contents are far larger than any real document.
    The declared sizes are binding: Python's zip reader stops at them when unpacking."""
    if len(infos) > MAX_ZIP_ENTRIES:
        raise ParseError(f"This {ext} file holds {len(infos):,} parts, more than a real document has.")
    unpacked = sum(max(0, i.file_size) for i in infos)
    if unpacked > MAX_ZIP_UNPACKED or (unpacked > ZIP_RATIO_FLOOR and unpacked > MAX_ZIP_RATIO * max(packed, 1)):
        raise ParseError(
            f"This {ext} file unpacks to {unpacked / 1024**2:,.0f} MB, far more than a real document. "
            "Open it and save it again, or upload it as a PDF."
        )


def read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------- PPTX


_NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "adec": "http://schemas.microsoft.com/office/drawing/2017/decorative",
}
_R_EMBED = f"{{{_NS['r']}}}embed"
_RASTER = {"image/png", "image/jpeg", "image/gif", "image/bmp", "image/tiff", "image/webp", "image/x-wmf", "image/x-emf"}


def _openable_copy(path: Path, family: str):
    """Shows, templates and macro files differ from .pptx/.docx only in one content type,
    which python-pptx and python-docx refuse. Return an in-memory copy declared as the plain kind."""
    import io

    plain = (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
        if family == ".pptx"
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    )
    variants = re.compile(
        r"application/vnd\.(?:openxmlformats-officedocument|ms-powerpoint|ms-word)[\w.-]*?"
        r"\.(?:slideshow|template|presentation|document)(?:\.macroEnabled)?\.main\+xml",
        re.I,
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = variants.sub(plain, data.decode("utf-8")).encode("utf-8")
            dst.writestr(item, data)
    buf.seek(0)
    return buf


def _is_decorative(el) -> bool:
    """PowerPoint and Word let authors mark a shape as decorative (no meaning, skipped by screen readers)."""
    return any(d.get("val") in ("1", "true") for d in el.iter(f"{{{_NS['adec']}}}decorative"))


def _owner_shape(el):
    """The slide shape (picture, shape, frame) an element sits in."""
    node = el
    while node is not None:
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in ("pic", "sp", "graphicFrame", "cxnSp") and node.getparent() is not None:
            return node
        node = node.getparent()
    return None


def _xml_pictures(root, part, out: list[tuple[str, bytes]]) -> int:
    """Every embedded picture under `root`: picture shapes, picture placeholders and shapes
    filled with a picture (how Canva and many templates place images). Decorative ones are
    skipped; their count is returned. Content in an mc:Fallback is a duplicate and skipped."""
    decorative = 0
    seen: set[str] = set()
    for blip in root.iter(f"{{{_NS['a']}}}blip"):
        rid = blip.get(_R_EMBED)
        if not rid or rid in seen:
            continue
        if any(anc.tag == f"{{{_NS['mc']}}}Fallback" for anc in blip.iterancestors()):
            continue
        seen.add(rid)
        owner = _owner_shape(blip)
        if owner is not None and _is_decorative(owner):
            decorative += 1
            continue
        try:
            target = part.related_part(rid)
            ctype = (target.content_type or "").lower()
            blob = target.blob
        except Exception:
            continue
        if ctype in _RASTER and len(blob) >= MIN_PICTURE_BYTES:
            out.append((ctype, blob))
    return decorative


def _shape_text(shape, out: list[str]) -> None:
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        for sub in shape.shapes:
            _shape_text(sub, out)
        return
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            cells = [clean_text(c.text) for c in row.cells]
            if any(cells):
                out.append(" | ".join(cells))
        return
    if getattr(shape, "has_chart", False) and shape.has_chart:
        out.extend(_chart_text(shape.chart))
        return
    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        for para in shape.text_frame.paragraphs:
            txt = "".join(run.text for run in para.runs) or para.text
            txt = clean_text(txt)
            if txt:
                indent = "  " * min(int(para.level or 0), 4)
                out.append(f"{indent}- {txt}" if para.level else txt)


def _chart_text(chart) -> list[str]:
    """A chart's title, axis categories and series names: the words a slide's chart teaches with."""
    lines: list[str] = []
    try:
        if chart.has_title and chart.chart_title.has_text_frame:
            t = clean_text(chart.chart_title.text_frame.text)
            if t:
                lines.append(f"Chart: {t}")
        plot = chart.plots[0] if len(chart.plots) else None
        if plot is not None:
            cats = [clean_text(str(c)) for c in plot.categories if str(c).strip()]
            if cats:
                lines.append("Categories: " + ", ".join(cats[:30]))
            names = [clean_text(s.name) for s in plot.series if s.name]
            if names:
                lines.append("Series: " + ", ".join(names[:12]))
    except Exception:
        pass
    return lines


def _smartart_text(slide) -> list[str]:
    """SmartArt keeps its words in a separate diagram part that python-pptx does not read."""
    lines: list[str] = []
    for rel_ids in slide._element.iter(f"{{{_NS['dgm']}}}relIds"):
        rid = rel_ids.get(f"{{{_NS['r']}}}dm")
        if not rid:
            continue
        try:
            from lxml import etree

            data = etree.fromstring(slide.part.related_part(rid).blob)
        except Exception:
            continue
        for pt in data.iter(f"{{{_NS['dgm']}}}pt"):
            words = clean_text("".join(t.text or "" for t in pt.iter(f"{{{_NS['a']}}}t")))
            if words:
                lines.append(f"- {words}")
    return lines


def _leftover_text(root, have: str) -> list[str]:
    """Text python-pptx does not reach (equations, alternate content, unusual containers):
    every text run in the XML that is not already in what was read."""
    joined = re.sub(r"\s+", " ", have).strip().lower()
    seen: set[str] = set()
    lines: list[str] = []
    for para in root.iter(f"{{{_NS['a']}}}p", f"{{{_NS['m']}}}oMath"):
        if any(anc.tag == f"{{{_NS['mc']}}}Fallback" for anc in para.iterancestors()):
            continue
        tags = (f"{{{_NS['a']}}}t", f"{{{_NS['m']}}}t")
        words = clean_text("".join(t.text or "" for t in para.iter(*tags)))
        key = re.sub(r"\s+", " ", words).strip().lower()
        if len(key) >= 2 and key not in joined and key not in seen:
            seen.add(key)
            lines.append(words)
    return lines


MIN_PICTURE_BYTES = 5_000  # smaller pictures are icons and bullets
MAX_PICTURES_PER_SLIDE = 4
REPEATED_PICTURE_SLIDES = 3  # the same picture on this many slides is a logo or template


def parse_pptx(path: Path) -> ParsedDoc:
    import hashlib

    from pptx import Presentation

    try:
        try:
            prs = Presentation(str(path))
        except Exception:
            prs = Presentation(_openable_copy(path, ".pptx"))  # a show, template or macro file
    except Exception as e:
        raise ParseError(f"Could not open the presentation: {e}") from e

    units: list[Unit] = []
    blank: list[int] = []
    decorative_only: list[int] = []
    pictures: dict[int, list[tuple[str, bytes]]] = {}
    decor: dict[int, int] = {}
    seen_on: dict[str, set[int]] = {}
    for i, slide in enumerate(prs.slides, start=1):
        pics: list[tuple[str, bytes]] = []
        try:
            decor[i] = _xml_pictures(slide._element, slide.part, pics)
        except Exception:
            decor[i] = 0
        for _mime, blob in pics:
            seen_on.setdefault(hashlib.sha1(blob).hexdigest(), set()).add(i)
        pictures[i] = pics

    for i, slide in enumerate(prs.slides, start=1):
        pics = [
            (mime, blob)
            for mime, blob in pictures.get(i, [])
            if len(seen_on[hashlib.sha1(blob).hexdigest()]) < REPEATED_PICTURE_SLIDES
        ][:MAX_PICTURES_PER_SLIDE]
        title = ""
        try:
            if slide.shapes.title is not None and slide.shapes.title.has_text_frame:
                title = clean_text(slide.shapes.title.text_frame.text).replace("\n", " ")
        except Exception:
            title = ""

        body: list[str] = []
        for shape in slide.shapes:
            try:
                if title and shape == slide.shapes.title:
                    continue
                _shape_text(shape, body)
            except Exception:
                continue
        try:
            body += _smartart_text(slide)
        except Exception:
            pass
        try:
            body += _leftover_text(slide._element, "\n".join([title, *body]))
        except Exception:
            pass

        notes = ""
        try:
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
                notes = clean_text(slide.notes_slide.notes_text_frame.text)
        except Exception:
            notes = ""

        parts: list[str] = []
        if title:
            parts.append(title)
        if body:
            parts.append("\n".join(body))
        if notes:
            parts.append(f"Speaker notes: {notes}")
        text = clean_text("\n".join(parts))
        if not text and not pics:
            (decorative_only if decor.get(i) else blank).append(i)
            continue
        units.append(Unit(no=i, kind="slide", locator=f"Slide {i}", title=title, text=text, images=pics))

    notes_out: list[str] = []
    if decorative_only:
        notes_out.append(
            f"Skipped {len(decorative_only)} slide(s) holding only a picture marked as decorative, such as a "
            f"closing “Thank you”: {_compact_ranges(decorative_only)}."
        )
    if blank:
        notes_out.append(f"Skipped {len(blank)} blank slide(s): {_compact_ranges(blank)}.")
    if not units:
        raise ParseError("No text or pictures could be found on any slide in this presentation.")
    return ParsedDoc(units=units, parser="python-pptx", notes=notes_out)


def _compact_ranges(nums: list[int]) -> str:
    nums = sorted(set(nums))
    out: list[str] = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        out.append(f"{start}" if start == prev else f"{start}-{prev}")
        start = prev = n
    out.append(f"{start}" if start == prev else f"{start}-{prev}")
    return ", ".join(out)


# --------------------------------------------------------------------------- PDF


def docling_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("docling") is not None
    except Exception:
        return False


def _pdf_page_guard(path: Path) -> None:
    """The page limit, for engines that do not open the PDF with PyMuPDF first."""
    import pymupdf as fitz

    try:
        with fitz.open(str(path)) as doc:
            pages = doc.page_count
    except Exception as e:
        raise ParseError(f"Could not open the PDF: {e}") from e
    if pages > MAX_PDF_PAGES:
        raise ParseError(f"The PDF has {pages:,} pages. Split it into files of at most {MAX_PDF_PAGES:,} pages.")


def _pdf_native(path: Path, unit_kind: str) -> ParsedDoc:
    import pymupdf as fitz

    try:
        doc = fitz.open(str(path))
    except Exception as e:
        raise ParseError(f"Could not open the PDF: {e}") from e
    if doc.needs_pass and not doc.authenticate(""):  # many "protected" PDFs only restrict printing
        doc.close()
        raise ParseError("The PDF is password-protected. Remove the password and upload it again.")
    if doc.page_count > MAX_PDF_PAGES:
        pages = doc.page_count
        doc.close()
        raise ParseError(f"The PDF has {pages:,} pages. Split it into files of at most {MAX_PDF_PAGES:,} pages.")

    word = "Slide" if unit_kind == "slide" else "Page"
    units: list[Unit] = []
    sparse: list[int] = []
    rendered = 0
    try:
        for i, page in enumerate(doc, start=1):
            text = clean_text(page.get_text("text", sort=True))
            thin = len(text) < MIN_PAGE_CHARS
            if thin:
                sparse.append(i)
            # A page is worth showing to the model when it is a scan, or carries a picture
            # or a drawn diagram (many vector paths) that its text layer cannot convey.
            try:
                visual = thin or bool(page.get_images()) or len(page.get_drawings()) > PDF_DIAGRAM_PATHS
            except Exception:
                visual = thin
            images: list[tuple[str, bytes]] = []
            if visual and rendered < MAX_RENDERED_PAGES:
                try:
                    pix = page.get_pixmap(matrix=fitz.Matrix(1.6, 1.6), alpha=False)
                    images = [("image/png", pix.tobytes("png"))]
                    rendered += 1
                except Exception:
                    images = []
            if not text and not images:
                continue
            title = text.split("\n", 1)[0][:200] if unit_kind == "slide" and text else ""
            units.append(Unit(no=i, kind=unit_kind, locator=f"{word} {i}", title=title, text=text, images=images))
    finally:
        doc.close()

    if not units:
        raise ParseError("This PDF has no pages with text or pictures.")
    return ParsedDoc(units=units, parser="pymupdf", warnings=[], scanned=sparse)


_docling_converter = None


def _pdf_docling(path: Path, unit_kind: str) -> ParsedDoc:
    global _docling_converter
    from docling.document_converter import DocumentConverter

    if _docling_converter is None:
        _docling_converter = DocumentConverter()
    try:
        result = _docling_converter.convert(str(path))
    except Exception as e:
        raise ParseError(f"Docling could not convert the PDF: {e}") from e

    doc = result.document
    word = "Slide" if unit_kind == "slide" else "Page"
    units: list[Unit] = []
    for page_no in sorted(doc.pages.keys()):
        try:
            md = doc.export_to_markdown(page_no=page_no)
        except Exception:
            md = ""
        text = clean_text(re.sub(r"<!--.*?-->", "", md, flags=re.S))
        if not text:
            continue
        title = ""
        m = re.search(r"^#+\s*(.+)$", text, flags=re.M)
        if m:
            title = m.group(1).strip()[:200]
        units.append(Unit(no=int(page_no), kind=unit_kind, locator=f"{word} {page_no}", title=title, text=text))
    if not units:
        raise ParseError("Docling found no text in this PDF.")
    return ParsedDoc(units=units, parser="docling", warnings=[])


def parse_pdf(path: Path, unit_kind: str = "page", engine: str = "auto") -> ParsedDoc:
    if engine == "docling":
        if not docling_available():
            raise ParseError(
                "LECTRACE_PDF_ENGINE is set to docling but Docling is not installed. "
                "Run: pip install -r requirements-optional.txt"
            )
        _pdf_page_guard(path)
        return _pdf_docling(path, unit_kind)

    native: ParsedDoc | None = None
    native_err: ParseError | None = None
    try:
        native = _pdf_native(path, unit_kind)
    except ParseError as e:
        native_err = e

    if engine == "native" or not docling_available():
        if native is None:
            raise native_err  # type: ignore[misc]
        return native

    # auto: keep the fast native result unless it looks like a scan.
    looks_scanned = native is None or bool(native.scanned)
    if not looks_scanned:
        return native  # type: ignore[return-value]
    try:
        return _pdf_docling(path, unit_kind)
    except ParseError:
        if native is not None:
            return native
        raise


# --------------------------------------------------------------------------- DOCX


_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _open_docx(path: Path):
    import docx

    try:
        try:
            return docx.Document(str(path))
        except Exception:
            return docx.Document(_openable_copy(path, ".docx"))  # a template or macro file
    except Exception as e:
        raise ParseError(f"Could not open the Word document: {e}") from e


def _w_text(el) -> str:
    """All the words in a Word element, in reading order: runs, hyperlinks, text boxes and
    equations included. The duplicate copy Word keeps in mc:Fallback is skipped."""
    out: list[str] = []
    fallback = f"{{{_NS['mc']}}}Fallback"
    for node in el.iter(f"{{{_W}}}t", f"{{{_NS['m']}}}t", f"{{{_W}}}tab", f"{{{_W}}}br", f"{{{_W}}}p"):
        if any(anc.tag == fallback for anc in node.iterancestors()):
            continue
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "t":
            out.append(node.text or "")
        elif tag == "tab":
            out.append(" ")
        elif tag in ("br", "p") and node is not el:
            out.append("\n")
    return clean_text("".join(out))


def _docx_walk(path: Path, with_pictures: bool = False) -> list[tuple[str, str, list[tuple[str, bytes]]]]:
    """(style, text, pictures) blocks in document order: paragraphs, tables (cell by cell,
    so exam papers laid out as tables keep their content) and content controls."""
    document = _open_docx(path)
    part = document.part
    blocks: list[tuple[str, str, list[tuple[str, bytes]]]] = []
    styles: dict[str, str] = {}
    try:
        for st in document.styles:
            if getattr(st, "style_id", None):
                styles[st.style_id] = st.name or ""
    except Exception:
        pass

    def pics(el) -> list[tuple[str, bytes]]:
        out: list[tuple[str, bytes]] = []
        if with_pictures:
            try:
                _xml_pictures(el, part, out)
            except Exception:
                pass
        return out

    def walk(container) -> None:
        for child in container.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                style_el = child.find(f"{{{_W}}}pPr/{{{_W}}}pStyle")
                style = styles.get(style_el.get(f"{{{_W}}}val"), "") if style_el is not None else ""
                txt, images = _w_text(child), pics(child)
                if txt or images:
                    blocks.append((style, txt, images))
            elif tag == "tbl":
                for row in child.iter(f"{{{_W}}}tr"):
                    seen: list[str] = []
                    for cell in row.iterchildren(f"{{{_W}}}tc"):
                        txt = _w_text(cell).replace("\n", " ")
                        if txt and (not seen or seen[-1] != txt):  # merged cells repeat
                            seen.append(txt)
                    if seen:
                        blocks.append(("table", " | ".join(seen), pics(row)))
            elif tag in ("sdt", "sdtContent", "customXml", "smartTag"):
                content = child.find(f"{{{_W}}}sdtContent") if tag == "sdt" else child
                if content is not None:
                    walk(content)

    walk(document.element.body)
    return blocks


def docx_blocks(path: Path) -> list[tuple[str, str]]:
    """Return (style, text) blocks in document order, tables included."""
    return [(style, txt) for style, txt, _p in _docx_walk(path) if txt]


def parse_docx(path: Path) -> ParsedDoc:
    blocks = _docx_walk(path, with_pictures=True)
    if not blocks:
        raise ParseError("The Word document contains no text or pictures.")

    sections: list[tuple[str, list[str], list[tuple[str, bytes]]]] = []
    current_title: str = ""
    current: list[str] = []
    images: list[tuple[str, bytes]] = []
    for style, txt, pics in blocks:
        is_heading = bool(txt) and (style.lower().startswith("heading") or style.lower() == "title")
        if is_heading:
            if current or images:
                sections.append((current_title, current, images))
            current_title, current, images = txt, [txt], []
        else:
            if txt:
                current.append(txt)
            images.extend(pics)
    if current or images:
        sections.append((current_title, current, images))

    units = [
        Unit(no=i, kind="section", locator=f"Section {i}", title=title, text=clean_text("\n".join(lines)),
             images=imgs[:MAX_PICTURES_PER_SLIDE])
        for i, (title, lines, imgs) in enumerate(sections, start=1)
    ]  # fmt: skip
    return ParsedDoc(units=units, parser="python-docx", warnings=[])


def docx_plain_text(path: Path) -> str:
    return "\n".join(txt for _style, txt in docx_blocks(path))


# --------------------------------------------------------------------------- text, markdown

_MD_HEADING = re.compile(r"^(#{1,4})\s+(.*\S)\s*$")
_RULE = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,}|={3,})\s*$")


def parse_text(path: Path) -> ParsedDoc:
    text = clean_text(read_text_file(path))
    if not text:
        raise ParseError("The file contains no text.")

    sections: list[tuple[str, list[str]]] = []
    title, lines = "", []
    for ln in text.split("\n"):
        m = _MD_HEADING.match(ln)
        if m or _RULE.match(ln):
            if any(x.strip() for x in lines):
                sections.append((title, lines))
            title, lines = (m.group(2) if m else ""), ([m.group(2)] if m else [])
            continue
        lines.append(ln)
    if any(x.strip() for x in lines):
        sections.append((title, lines))

    units = [
        Unit(no=i, kind="section", locator=f"Section {i}", title=t, text=clean_text("\n".join(ls)))
        for i, (t, ls) in enumerate(sections, start=1)
    ]
    units = [u for u in units if u.text]
    if not units:
        raise ParseError("The file contains no text.")
    return ParsedDoc(units=units, parser="text", warnings=[])


# --------------------------------------------------------------------------- transcripts

_TS = re.compile(
    r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[.,](\d{1,3})\s*-->\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"
)
_TAG = re.compile(r"<[^>]+>")
SEGMENT_SECONDS = 75
SEGMENT_MAX_CHARS = 1100


def _secs(h: str | None, m: str, s: str) -> int:
    return int(h or 0) * 3600 + int(m) * 60 + int(s)


def _clock(total: int) -> str:
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def parse_timed_transcript(path: Path) -> ParsedDoc:
    raw = read_text_file(path).replace("\r\n", "\n").replace("\r", "\n")
    cues: list[tuple[int, int, str]] = []
    start = end = None
    buf: list[str] = []

    def flush() -> None:
        nonlocal start, end, buf
        if start is not None and buf:
            txt = clean_text(_TAG.sub("", " ".join(buf)))
            if txt:
                cues.append((start, end or start, txt))
        start, end, buf = None, None, []

    for ln in raw.split("\n"):
        m = _TS.search(ln)
        if m:
            flush()
            start = _secs(m.group(1), m.group(2), m.group(3))
            end = _secs(m.group(5), m.group(6), m.group(7))
            continue
        s = ln.strip()
        if not s:
            flush()
            continue
        if start is None:
            continue  # header lines (WEBVTT, NOTE) and SRT counters
        buf.append(s)
    flush()

    if not cues:
        raise ParseError("No timed captions were found in this transcript file.")

    # Captions often repeat rolling text; drop consecutive duplicates.
    deduped: list[tuple[int, int, str]] = []
    for c in cues:
        if deduped and deduped[-1][2] == c[2]:
            deduped[-1] = (deduped[-1][0], c[1], c[2])
        else:
            deduped.append(c)

    units: list[Unit] = []
    seg_start, seg_end, seg_text = deduped[0][0], deduped[0][1], []
    size = 0
    for s, e, txt in deduped:
        if seg_text and (s - seg_start >= SEGMENT_SECONDS or size + len(txt) > SEGMENT_MAX_CHARS):
            units.append(_segment(len(units) + 1, seg_start, seg_end, seg_text))
            seg_start, seg_text, size = s, [], 0
        seg_text.append(txt)
        seg_end = e
        size += len(txt) + 1
    if seg_text:
        units.append(_segment(len(units) + 1, seg_start, seg_end, seg_text))
    return ParsedDoc(units=units, parser="transcript", warnings=[])


def _segment(no: int, start: int, end: int, texts: list[str]) -> Unit:
    return Unit(
        no=no,
        kind="segment",
        locator=f"{_clock(start)}-{_clock(end)}",
        title="",
        text=clean_text(" ".join(texts)),
        start=start,
        end=end,
    )


def parse_plain_transcript(path: Path) -> ParsedDoc:
    text = clean_text(read_text_file(path))
    if not text:
        raise ParseError("The transcript contains no text.")
    parts = split_long_text(text.replace("\n", " "), target=900, hard_max=1200)
    units = [
        Unit(no=i, kind="segment", locator=f"Part {i}", title="", text=p) for i, p in enumerate(parts, start=1)
    ]
    return ParsedDoc(units=units, parser="transcript-text", warnings=[
        "This transcript has no timestamps, so citations point to numbered parts instead of times."
    ])


# --------------------------------------------------------------------------- splitting

_SENT_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'])")


def split_long_text(text: str, target: int = 1000, hard_max: int = 1400) -> list[str]:
    """Split text into passages near `target` characters on paragraph, then sentence, boundaries."""
    text = text.strip()
    if len(text) <= hard_max:
        return [text] if text else []

    pieces: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= hard_max:
            pieces.append(para)
            continue
        for chunk in re.split(r"\n", para):
            chunk = chunk.strip()
            if not chunk:
                continue
            if len(chunk) <= hard_max:
                pieces.append(chunk)
                continue
            for sent in _SENT_END.split(chunk):
                sent = sent.strip()
                while len(sent) > hard_max:  # no sentence boundary at all
                    cut = sent.rfind(" ", 0, hard_max)
                    cut = cut if cut > hard_max // 2 else hard_max
                    pieces.append(sent[:cut].strip())
                    sent = sent[cut:].strip()
                if sent:
                    pieces.append(sent)

    out: list[str] = []
    buf = ""
    for p in pieces:
        if not buf:
            buf = p
        elif len(buf) + 1 + len(p) <= target or len(buf) < target // 3:
            if len(buf) + 1 + len(p) <= hard_max:
                buf = f"{buf}\n{p}"
            else:
                out.append(buf)
                buf = p
        else:
            out.append(buf)
            buf = p
    if buf:
        out.append(buf)
    return out


# --------------------------------------------------------------------------- entry points


def parse_image(path: Path) -> ParsedDoc:
    """A photo or scan of a board, handout or slide: one page, read by the model at upload."""
    mime = {".png": "image/png", ".webp": "image/webp"}.get(path.suffix.lower(), "image/jpeg")
    data = path.read_bytes()
    return ParsedDoc(
        units=[Unit(no=1, kind="page", locator="Page 1", title="", text="", images=[(mime, data)])],
        parser="image",
        notes=["This is a picture, so its content is read by the AI model and marked as such."],
    )


def unsupported_message(ext: str, allowed: set[str]) -> str:
    legacy = LEGACY_EXT.get(ext)
    if legacy:
        return f"{ext} files cannot be read. Open the file and save it as {legacy}, then upload that."
    return f"Unsupported file type '{ext or 'none'}'. Use one of: {', '.join(sorted(allowed))}."


def parse_lecture_file(path: Path, kind: str = "slides", pdf_engine: str = "auto") -> ParsedDoc:
    """Parse one teaching material. `kind` is slides | notes | transcript."""
    ext = path.suffix.lower()
    if ext not in ALLOWED_LECTURE_EXT:
        raise ParseError(unsupported_message(ext, ALLOWED_LECTURE_EXT))
    if ext in MEDIA_EXT:
        raise ParseError("A recording is transcribed by the AI model, not parsed as a document.")
    sniff(path)
    if ext in PPTX_LIKE:
        return parse_pptx(path)
    if ext == ".pdf":
        return parse_pdf(path, unit_kind="slide" if kind == "slides" else "page", engine=pdf_engine)
    if ext in DOCX_LIKE:
        return parse_docx(path)
    if ext in IMAGE_EXT:
        return parse_image(path)
    if ext in {".vtt", ".srt"}:
        return parse_timed_transcript(path)
    if kind == "transcript":
        return parse_plain_transcript(path)
    return parse_text(path)


def parse_transcript_file(path: Path) -> ParsedDoc:
    """Parse a transcript attached to a recording: timed captions, or plain text."""
    ext = path.suffix.lower()
    if ext not in TRANSCRIPT_EXT:
        raise ParseError(unsupported_message(ext, TRANSCRIPT_EXT))
    sniff(path)
    return parse_timed_transcript(path) if ext in {".vtt", ".srt"} else parse_plain_transcript(path)


def media_mime(path: Path | str) -> str:
    """The mime type of a recording, or "" when the file is not one."""
    ext = Path(path).suffix.lower()
    return VIDEO_MIME.get(ext) or AUDIO_MIME.get(ext) or ""


def extract_paper_text(path: Path, pdf_engine: str = "auto") -> tuple[str, list[str]]:
    """Return the full text of an exam paper file, plus any warnings."""
    ext = path.suffix.lower()
    if ext not in ALLOWED_PAPER_EXT:
        raise ParseError(unsupported_message(ext, ALLOWED_PAPER_EXT))
    sniff(path)
    if ext in DOCX_LIKE:
        return clean_text(docx_plain_text(path)), []
    if ext == ".pdf":
        doc = parse_pdf(path, unit_kind="page", engine=pdf_engine)
        warnings = list(doc.warnings)
        if doc.scanned:
            warnings.append(
                f"Page(s) {_compact_ranges(doc.scanned)} of the paper have little or no selectable text and may be "
                "scanned. Check the extracted questions carefully, or paste the text instead."
            )
        return clean_text("\n\n".join(u.text for u in doc.units if u.text)), warnings
    return clean_text(read_text_file(path)), []
