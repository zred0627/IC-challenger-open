"""`extract`: the text extraction every run uses to read the report.

Writes UTF-8 / LF text to `<workspace>/.ic-work/<run_id>/extract/<file name>.txt`. Formats: pdf (vendored
pypdf), docx, pptx (zip + XML, including chart data and speaker notes), txt.

Pages whose content is a picture (image-only PDF pages, picture-only slides) are exported as image
files for the host model to transcribe (prompts/step0-transcribe.md), and run through Windows OCR so
`--verify` can check every number of the transcript against an independent reading.
"""

from __future__ import annotations

import argparse
import importlib
import json
import posixpath
import re
import shutil
import struct
import sys
import unicodedata
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn, cast
from xml.etree import ElementTree

from iccalc import ocr
from iccalc.run import (
    WORK_DIR_NAME,
    RunError,
    load_json_object,
    resolve_run_dir,
    touch_activity,
    write_json_atomic,
    write_text_atomic,
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
R_EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
CELL_SEPARATOR = " | "
SUPPORTED = (".pdf", ".docx", ".pptx", ".txt")

# A page with fewer visible characters than this, but with a picture, is read from the picture.
IMAGE_PAGE_MAX_CHARS = 50
# Smaller pictures are logos and icons, never page content.
MIN_IMAGE_SIDE = 100
IMAGE_NOTE = (
    "【本页正文在图片中，见返回的 images；按 prompts/step0-transcribe.md 转写】"
)
RECHECKED_MARK = "【已复核】"
UNCLEAR_MARK = "【看不清】"


@dataclass
class PageImage:
    page: int
    data: bytes
    ext: str  # "png" or "jpg"


@dataclass
class Extracted:
    text: str
    pages: int
    images: list[PageImage] = field(default_factory=list[PageImage])
    unreadable: dict[int, str] = field(default_factory=dict[int, str])


class _Unsupported(Exception):
    """An image encoding this reader cannot turn into PNG / JPEG; the message names it."""


def _visible_chars(text: str) -> int:
    return len("".join(text.split()))


# ---------------------------------------------------------------------------
# Shared XML helpers
# ---------------------------------------------------------------------------


def _paragraph_text(paragraph: ElementTree.Element, ns: str, tab: bool) -> str:
    """Concatenate run text. `pPr` / `rPr` are skipped: they hold tab-stop definitions, not content."""
    parts: list[str] = []

    def walk(element: ElementTree.Element) -> None:
        for child in element:
            tag = child.tag
            if tag in (MC_FALLBACK, ns + "pPr", ns + "rPr"):
                continue
            if tag == ns + "t":
                parts.append(child.text or "")
            elif tag == ns + "br" or tag == ns + "cr":
                parts.append("\n")
            elif tag == ns + "tab" and tab:
                parts.append("\t")
            else:
                walk(child)

    walk(paragraph)
    return "".join(parts)


def _row_line(cells: list[list[str]]) -> str:
    return CELL_SEPARATOR.join(" ".join(s for s in lines if s) for lines in cells)


# ---------------------------------------------------------------------------
# PNG writer (stdlib only)
# ---------------------------------------------------------------------------


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _png(
    width: int,
    height: int,
    bit_depth: int,
    color_type: int,
    pixels: bytes,
    palette: bytes | None = None,
) -> bytes:
    """`pixels` holds `height` rows of packed samples, each row padded to a whole byte."""
    channels = {0: 1, 2: 3, 3: 1}[color_type]
    row_bytes = (width * channels * bit_depth + 7) // 8
    raw = b"".join(
        b"\x00" + pixels[y * row_bytes : (y + 1) * row_bytes] for y in range(height)
    )
    header = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    chunks = _png_chunk(b"IHDR", header)
    if palette is not None:
        chunks += _png_chunk(b"PLTE", palette)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunks
        + _png_chunk(b"IDAT", zlib.compress(raw, 6))
        + _png_chunk(b"IEND", b"")
    )


# ---------------------------------------------------------------------------
# docx
# ---------------------------------------------------------------------------


def _docx_blocks(container: ElementTree.Element) -> list[str]:
    lines: list[str] = []
    for child in container:
        if child.tag == W + "p":
            lines.append(_paragraph_text(child, W, tab=True))
        elif child.tag == W + "tbl":
            lines.extend(_docx_table(child))
        elif child.tag == W + "sdt":
            content = child.find(W + "sdtContent")
            if content is not None:
                lines.extend(_docx_blocks(content))
    return lines


def _docx_table(table: ElementTree.Element) -> list[str]:
    rows: list[str] = []
    for row in table.findall(W + "tr"):
        cells = [
            [line.strip() for line in _docx_blocks(cell)]
            for cell in row.findall(W + "tc")
        ]
        rows.append(_row_line(cells))
    return rows


def _extract_docx(path: Path) -> Extracted:
    with zipfile.ZipFile(path) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    body = root.find(W + "body")
    lines = _docx_blocks(body) if body is not None else []
    return Extracted("\n".join(lines), 1)


# ---------------------------------------------------------------------------
# pptx
# ---------------------------------------------------------------------------


def _rels(archive: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """Relationship id -> (type, archive member) for `part`; external targets are left out."""
    folder, name = posixpath.split(part)
    rels_name = posixpath.join(folder, "_rels", name + ".rels")
    if rels_name not in archive.namelist():
        return {}
    mapping: dict[str, tuple[str, str]] = {}
    for rel in ElementTree.fromstring(archive.read(rels_name)).iter(REL):
        if rel.get("TargetMode") == "External":
            continue
        rel_id, target = rel.get("Id"), rel.get("Target")
        if rel_id and target:
            member = posixpath.normpath(posixpath.join(folder, target)).lstrip("/")
            mapping[rel_id] = (rel.get("Type", ""), member)
    return mapping


def _chart_points(element: ElementTree.Element | None) -> dict[int, str]:
    if element is None:
        return {}
    points: dict[int, str] = {}
    for point in element.iter(C + "pt"):
        value = point.find(C + "v")
        try:
            index = int(point.get("idx", ""))
        except ValueError:
            continue
        if value is not None and value.text is not None:
            points[index] = points.get(index, "") + value.text
    return points


def _chart_lines(archive: zipfile.ZipFile, member: str) -> list[str]:
    """Series names, categories and cached values of one chart part, as ` | ` rows."""
    if member not in archive.namelist():
        return ["[图表] 无法读取"]
    root = ElementTree.fromstring(archive.read(member))
    title_el = root.find(f"{C}chart/{C}title")
    title = (
        "".join(t.text or "" for t in title_el.iter(A + "t"))
        if title_el is not None
        else ""
    )
    lines = [f"[图表] {title}".rstrip()]
    formats: set[str] = set()
    # Columns come from the first series that has categories, so later series stay aligned.
    columns: list[int] | None = None
    for series in root.iter(C + "ser"):
        name_points = _chart_points(series.find(C + "tx"))
        name_el = series.find(f"{C}tx/{C}v")
        name = "".join(name_points[i] for i in sorted(name_points)) or (
            name_el.text if name_el is not None and name_el.text else "系列"
        )
        cat_el = series.find(C + "cat")
        if cat_el is None:
            cat_el = series.find(C + "xVal")
        val_el = series.find(C + "val")
        if val_el is None:
            val_el = series.find(C + "yVal")
        categories = _chart_points(cat_el)
        values = _chart_points(val_el)
        if columns is None and categories:
            columns = sorted(categories)
            lines.append(
                CELL_SEPARATOR.join(["类别", *(categories[i] for i in columns)])
            )
        indexes = columns if columns is not None else sorted(values)
        lines.append(CELL_SEPARATOR.join([name, *(values.get(i, "") for i in indexes)]))
        if val_el is not None:
            for code in val_el.iter(C + "formatCode"):
                if code.text and code.text != "General":
                    formats.add(code.text)
    if formats:
        lines.append(f"（数值为原始值，原图显示格式：{'、'.join(sorted(formats))}）")
    return lines


@dataclass
class _Slide:
    rels: dict[str, tuple[str, str]]
    lines: list[str] = field(default_factory=list[str])
    pictures: list[str] = field(default_factory=list[str])


def _pptx_lines(
    archive: zipfile.ZipFile, element: ElementTree.Element, slide: _Slide
) -> None:
    for child in element:
        if child.tag == MC_FALLBACK:
            continue
        if child.tag == A + "p":
            slide.lines.append(_paragraph_text(child, A, tab=False))
        elif child.tag == A + "tbl":
            for row in child.findall(A + "tr"):
                cells: list[list[str]] = []
                for cell in row.findall(A + "tc"):
                    inner = _Slide(slide.rels)
                    _pptx_lines(archive, cell, inner)
                    cells.append([line.strip() for line in inner.lines])
                slide.lines.append(_row_line(cells))
        elif child.tag == C + "chart":
            target = slide.rels.get(child.get(R_ID, ""))
            if target is not None:
                slide.lines.extend(_chart_lines(archive, target[1]))
        elif child.tag == A + "blip":
            target = slide.rels.get(child.get(R_EMBED, ""))
            if target is not None:
                slide.pictures.append(target[1])
            _pptx_lines(archive, child, slide)
        else:
            _pptx_lines(archive, child, slide)


def _notes_lines(archive: zipfile.ZipFile, member: str) -> list[str]:
    """Text of the notes body placeholder only (not the slide thumbnail or slide number)."""
    root = ElementTree.fromstring(archive.read(member))
    lines: list[str] = []
    for shape in root.iter(P + "sp"):
        placeholder = shape.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
        if placeholder is None or placeholder.get("type") != "body":
            continue
        lines.extend(_paragraph_text(p, A, tab=False) for p in shape.iter(A + "p"))
    return [line for line in lines if line.strip()]


def _extract_pptx(path: Path) -> Extracted:
    result = Extracted("", 0)
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        slides = sorted(
            (int(match.group(1)), name)
            for name in names
            if (match := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name))
        )
        result.pages = len(slides)
        chunks: list[str] = []
        has_body = False
        for number, name in slides:
            slide = _Slide(_rels(archive, name))
            _pptx_lines(archive, ElementTree.fromstring(archive.read(name)), slide)
            body = "\n".join(slide.lines)
            if _visible_chars(body) < IMAGE_PAGE_MAX_CHARS and slide.pictures:
                exported = unsupported = 0
                for member in slide.pictures:
                    ext = posixpath.splitext(member)[1].lower()
                    if member in names and ext in (".png", ".jpg", ".jpeg"):
                        data = archive.read(member)
                        kind = "png" if ext == ".png" else "jpg"
                        result.images.append(PageImage(number, data, kind))
                        exported += 1
                    else:
                        unsupported += 1
                if exported:
                    slide.lines.append(IMAGE_NOTE)
                if unsupported:
                    result.unreadable[number] = (
                        "部分图片格式不支持" if exported else "图片格式不支持"
                    ) + "（仅支持 PNG、JPEG）"
            for rel_type, member in slide.rels.values():
                if rel_type.endswith("/notesSlide") and member in names:
                    notes = _notes_lines(archive, member)
                    if notes:
                        slide.lines.append("备注：")
                        slide.lines.extend(notes)
            has_body = has_body or any(line.strip() for line in slide.lines)
            chunks.append(f"--- 幻灯片 {number} ---\n" + "\n".join(slide.lines))
    # Slide markers are not content: blank decks fall through to the empty-text error.
    result.text = "\n\n".join(chunks) if has_body else ""
    return result


# ---------------------------------------------------------------------------
# pdf
# ---------------------------------------------------------------------------


def _resolved(value: Any) -> Any:
    return value.get_object() if hasattr(value, "get_object") else value


def _resolved_list(value: Any) -> list[Any] | None:
    value = _resolved(value)
    if not isinstance(value, list):
        return None
    return [_resolved(item) for item in cast(list[Any], value)]


def _names(value: Any) -> list[str]:
    if value is None:
        return []
    items = _resolved_list(value)
    return (
        [str(item) for item in items] if items is not None else [str(_resolved(value))]
    )


def _colorspace(value: Any) -> tuple[str, Any]:
    """('gray' | 'rgb' | 'cmyk' | 'indexed', detail). Raises _Unsupported for anything else."""
    items = _resolved_list(value)
    if items is not None:
        kind = str(items[0])
        if kind == "/ICCBased":
            components = int(items[1].get("/N", 3))
            known = {1: "gray", 3: "rgb", 4: "cmyk"}
            if components not in known:
                raise _Unsupported(f"颜色空间 ICCBased（{components} 通道）")
            return known[components], None
        if kind in ("/CalRGB", "/CalGray"):
            return ("rgb", None) if kind == "/CalRGB" else ("gray", None)
        if kind in ("/Indexed", "/I"):
            return "indexed", items
        raise _Unsupported(f"颜色空间 {kind}")
    name = str(_resolved(value))
    if name in ("/DeviceRGB", "/RGB"):
        return "rgb", None
    if name in ("/DeviceGray", "/G"):
        return "gray", None
    if name in ("/DeviceCMYK", "/CMYK"):
        return "cmyk", None
    raise _Unsupported(f"颜色空间 {name}")


def _composite_on_white(pixels: bytes, alpha: bytes, channels: int) -> bytes:
    if alpha.count(255) == len(alpha):
        return pixels
    out = bytearray(pixels)
    for index, a in enumerate(alpha):
        if a == 255:
            continue
        base = index * channels
        for offset in range(channels):
            value = out[base + offset]
            out[base + offset] = 255 - ((255 - value) * a + 127) // 255
    return bytes(out)


def _pdf_image(obj: Any) -> tuple[bytes, str]:
    filters = _names(obj.get("/Filter"))
    if filters and filters[-1] in ("/DCTDecode", "/DCT"):
        return obj.get_data(), "jpg"  # pypdf passes JPEG bytes through unchanged
    for name in ("/JPXDecode", "/JBIG2Decode", "/CCITTFaxDecode"):
        if name in filters:
            raise _Unsupported(f"图片编码 {name[1:]}")
    if obj.get("/ImageMask"):
        raise _Unsupported("图片遮罩")
    width, height = int(obj["/Width"]), int(obj["/Height"])
    bits = int(obj.get("/BitsPerComponent", 8))
    kind, detail = _colorspace(obj.get("/ColorSpace", "/DeviceGray"))
    data: bytes = obj.get_data()
    if bits == 16 and kind != "indexed":
        data, bits = data[0::2], 8  # keep the high byte of each sample
    channels = {"gray": 1, "rgb": 3, "cmyk": 4, "indexed": 1}[kind]
    row_bytes = (width * channels * bits + 7) // 8
    if len(data) < row_bytes * height:
        raise _Unsupported("图片数据不完整")
    data = data[: row_bytes * height]
    decode = _names(obj.get("/Decode"))
    if kind == "gray" and decode[:2] == ["1", "0"]:
        data = data.translate(bytes(255 - b for b in range(256)))
    if kind == "indexed":
        base_kind, _ = _colorspace(detail[1])
        lookup = detail[3]
        # pypdf may decode a hex lookup string as text; `original_bytes` keeps the raw bytes.
        if hasattr(lookup, "get_data"):
            table: bytes = lookup.get_data()
        else:
            table = bytes(getattr(lookup, "original_bytes", lookup))
        if base_kind == "gray":
            table = bytes(b for v in table for b in (v, v, v))
        elif base_kind != "rgb":
            raise _Unsupported("索引色的基础颜色空间")
        count = int(detail[2]) + 1
        if bits not in (1, 2, 4, 8) or len(table) < count * 3:
            raise _Unsupported("索引色参数")
        return _png(width, height, bits, 3, data, table[: count * 3]), "png"
    if bits != 8 and not (kind == "gray" and bits in (1, 2, 4)):
        raise _Unsupported(f"每通道 {bits} 位")
    if kind == "cmyk":
        rgb = bytearray(width * height * 3)
        for index in range(width * height):
            c, m, y, k = data[index * 4 : index * 4 + 4]
            white = 255 - k
            rgb[index * 3] = (255 - c) * white // 255
            rgb[index * 3 + 1] = (255 - m) * white // 255
            rgb[index * 3 + 2] = (255 - y) * white // 255
        data, kind, channels = bytes(rgb), "rgb", 3
    smask = obj.get("/SMask")
    if smask is not None and bits == 8:
        mask = smask.get_object()
        if (
            int(mask.get("/Width", 0)) == width
            and int(mask.get("/Height", 0)) == height
            and int(mask.get("/BitsPerComponent", 8)) == 8
        ):
            alpha: bytes = mask.get_data()[: width * height]
            if len(alpha) == width * height:
                data = _composite_on_white(data, alpha, channels)
    return _png(width, height, bits, 2 if kind == "rgb" else 0, data), "png"


def _decode_errors() -> tuple[type[Exception], ...]:
    """What a damaged or hostile image stream can raise; pypdf's own errors share one base."""
    pypdf_error: type[Exception] = importlib.import_module("pypdf.errors").PyPdfError
    return (
        pypdf_error,
        ValueError,
        IndexError,
        KeyError,
        TypeError,
        AttributeError,
        ArithmeticError,
        zlib.error,
    )


def _pdf_page_images(page: Any) -> tuple[list[tuple[bytes, str]], list[str]]:
    """Content images of a page (form XObjects included) and the reasons any were skipped."""
    found: list[tuple[bytes, str]] = []
    problems: list[str] = []
    seen: set[int] = set()

    def walk(resources: Any, depth: int) -> None:
        if resources is None or depth > 3:
            return
        xobjects = resources.get_object().get("/XObject")
        if xobjects is None:
            return
        for ref in xobjects.get_object().values():
            obj = ref.get_object()
            if id(obj) in seen:
                continue
            seen.add(id(obj))
            subtype = obj.get("/Subtype")
            if subtype == "/Form":
                walk(obj.get("/Resources"), depth + 1)
            elif subtype == "/Image":
                if (
                    min(int(obj.get("/Width", 0)), int(obj.get("/Height", 0)))
                    < MIN_IMAGE_SIDE
                ):
                    continue
                try:
                    found.append(_pdf_image(obj))
                except _Unsupported as error:
                    problems.append(str(error))
                except _decode_errors() as error:
                    # Damaged streams, decompression limits, malformed arrays: lose this image only.
                    problems.append(f"图片解码失败（{type(error).__name__}）")

    walk(page.get("/Resources"), 0)
    return found, problems


def _extract_pdf(path: Path) -> Extracted:
    pypdf: Any = importlib.import_module("pypdf")
    reader: Any = pypdf.PdfReader(str(path))
    result = Extracted("", len(reader.pages))
    chunks: list[str] = []
    for number, page in enumerate(reader.pages, 1):
        body: str = page.extract_text() or ""
        if _visible_chars(body) < IMAGE_PAGE_MAX_CHARS:
            try:
                images, problems = _pdf_page_images(page)
            except _decode_errors() as error:
                images, problems = [], [f"页面资源损坏（{type(error).__name__}）"]
            for data, ext in images:
                result.images.append(PageImage(number, data, ext))
            if images:
                body = (body.rstrip() + "\n" if body.strip() else "") + IMAGE_NOTE
            if problems:
                result.unreadable[number] = (
                    ("部分图片无法导出（" if images else "图片无法导出（")
                    + "、".join(sorted(set(problems)))
                    + "）"
                )
            elif not images and not body.strip():
                result.unreadable[number] = "无文字层，也没有可读的图片"
        chunks.append(f"--- 第 {number} 页 ---\n{body}")
    if not result.images and len(result.unreadable) == result.pages:
        raise RunError(
            f"no text extracted from {path.name}",
            code=2,
            extra={
                "reason": f"疑似扫描件：PDF 共 {result.pages} 页但无文字层，图片也无法导出",
                "pages": result.pages,
                "unreadable_pages": _unreadable_list(result.unreadable),
            },
        )
    result.text = "\n\n".join(chunks)
    return result


# ---------------------------------------------------------------------------
# txt
# ---------------------------------------------------------------------------


def _decode_text(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("gb18030")


def _extract_txt(path: Path) -> Extracted:
    return Extracted(_decode_text(path.read_bytes()), 1)


EXTRACTORS: dict[str, Callable[[Path], Extracted]] = {
    ".pdf": _extract_pdf,
    ".docx": _extract_docx,
    ".pptx": _extract_pptx,
    ".txt": _extract_txt,
}


# ---------------------------------------------------------------------------
# Command
# ---------------------------------------------------------------------------


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _unreadable_list(unreadable: dict[int, str]) -> list[dict[str, Any]]:
    return [{"page": page, "reason": unreadable[page]} for page in sorted(unreadable)]


def _source(run_id: str, file: str, workspace: Path | None) -> tuple[Path, Path]:
    run_dir = resolve_run_dir(run_id, workspace)
    touch_activity(run_dir)
    path = Path(file).resolve()
    if not path.is_file():
        raise RunError(f"file not found: {file}")
    return run_dir, path


def _write_images(
    run_id: str, run_dir: Path, path: Path, result: Extracted
) -> dict[str, Any]:
    """Write page images and their OCR text; return the JSON fields describing them."""
    pages_dir = run_dir / "extract" / f"{path.name}.pages"
    shutil.rmtree(pages_dir, ignore_errors=True)
    meta_path = run_dir / "extract" / f"{path.name}.pages.json"
    meta_path.unlink(missing_ok=True)
    if not result.images:
        return {"image_pages": [], "images": []}
    pages_dir.mkdir(parents=True)
    width = max(2, len(str(result.pages)))
    per_page: dict[int, int] = {}
    for image in result.images:
        per_page[image.page] = per_page.get(image.page, 0) + 1
    written: list[tuple[int, Path]] = []
    seen: dict[int, int] = {}
    for image in result.images:
        seen[image.page] = seen.get(image.page, 0) + 1
        suffix = f"-{seen[image.page]}" if per_page[image.page] > 1 else ""
        target = pages_dir / f"p{image.page:0{width}d}{suffix}.{image.ext}"
        target.write_bytes(image.data)
        written.append((image.page, target))
    try:
        language, texts = ocr.recognize([target for _, target in written], pages_dir)
        ocr_status, ocr_reason = "ok", None
    except ocr.OcrUnavailable as error:
        language, texts = None, {}
        ocr_status, ocr_reason = "unavailable", str(error)
    ocr_text: dict[str, str] = {}
    for page, target in written:
        if target in texts:
            key = str(page)
            ocr_text[key] = (ocr_text[key] + "\n" if key in ocr_text else "") + texts[
                target
            ]
    image_pages = sorted(per_page)
    write_json_atomic(
        meta_path,
        {
            "image_pages": image_pages,
            "ocr_status": ocr_status,
            "ocr_language": language,
            "ocr_text": ocr_text,
        },
    )
    base = f"{WORK_DIR_NAME}/{run_id}/extract/{path.name}.pages/"
    return {
        "image_pages": image_pages,
        "images": [base + target.name for _, target in written],
        "ocr": ocr_status,
        "ocr_reason": ocr_reason,
        "ocr_missing_pages": [p for p in image_pages if str(p) not in ocr_text]
        if ocr_status == "ok"
        else image_pages,
    }


def extract_file(
    run_id: str, file: str, workspace: Path | None = None
) -> dict[str, Any]:
    run_dir, path = _source(run_id, file, workspace)
    suffix = path.suffix.lower()
    extractor = EXTRACTORS.get(suffix)
    if extractor is None:
        raise RunError(
            f"unsupported format: {suffix or path.name}; supported: {', '.join(SUPPORTED)}",
            code=2,
        )
    try:
        result = extractor(path)
    except RunError:
        raise
    except Exception as error:
        # pypdf and the zip/XML readers raise many unrelated types for damaged files.
        raise RunError(
            f"cannot read {path.name}: {type(error).__name__}: {error}", code=2
        ) from error
    text = _normalize_newlines(result.text)
    if not text.strip():
        raise RunError(
            f"no text extracted from {path.name}",
            code=2,
            extra={"reason": "文件中未抽取到文本", "pages": result.pages},
        )
    target_dir = run_dir / "extract"
    target_dir.mkdir(exist_ok=True)
    write_text_atomic(target_dir / f"{path.name}.txt", text + "\n")
    return {
        "text_path": f"{WORK_DIR_NAME}/{run_id}/extract/{path.name}.txt",
        "pages": result.pages,
        **_write_images(run_id, run_dir, path, result),
        "unreadable_pages": _unreadable_list(result.unreadable),
    }


# ---------------------------------------------------------------------------
# --verify: numbers of the transcript against the OCR text
# ---------------------------------------------------------------------------

_FILE_HEADING = re.compile(r"^#\s*文件\s*[:：]\s*(.+?)\s*$")
_PAGE_HEADING = re.compile(r"^##\s*第\s*(\d+)\s*页")
_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
# Cross-references such as「见第 4 页」are not content numbers.
_PAGE_REF = re.compile(r"第\s*\d+\s*页")


def _digits_only(text: str) -> str:
    """NFKC (full-width digits and commas), drop whitespace and thousands separators.

    Chinese OCR reads a decimal point as a middle dot (实测「1，234·5」), so a dot-like mark
    between two digits counts as a decimal point.
    """
    lines = unicodedata.normalize("NFKC", text).splitlines()
    folded = "\n".join(re.sub(r"[\s,]", "", line) for line in lines)
    return re.sub(r"(?<=\d)[·•∙・。](?=\d)", ".", folded)


def _in_anchor(number: str, anchor: str) -> bool:
    """Whole-number match: 234 does not match 1234, 12.5 does not match 12.50 or 112.5."""
    pattern = rf"(?<![\d.]){re.escape(number)}(?!\.?\d)"
    return re.search(pattern, anchor) is not None


def _transcript_pages(text: str, file_name: str) -> dict[int, list[str]]:
    """Page -> lines of the sections belonging to `file_name` (all sections if no file headings)."""
    lines = text.splitlines()
    has_file_headings = any(_FILE_HEADING.match(line) for line in lines)
    current_file: str | None = None
    page: int | None = None
    pages: dict[int, list[str]] = {}
    for line in lines:
        file_match = _FILE_HEADING.match(line)
        if file_match:
            current_file, page = file_match.group(1), None
            continue
        page_match = _PAGE_HEADING.match(line)
        if page_match:
            page = int(page_match.group(1))
            if not has_file_headings or current_file == file_name:
                pages.setdefault(page, [])
            continue
        if page is not None and (not has_file_headings or current_file == file_name):
            pages[page].append(line)
    return pages


def verify_transcript(
    run_id: str, file: str, transcript: str, workspace: Path | None = None
) -> tuple[dict[str, Any], int]:
    run_dir, path = _source(run_id, file, workspace)
    try:
        meta = load_json_object(run_dir / "extract" / f"{path.name}.pages.json")
    except (OSError, ValueError) as error:
        raise RunError(
            f"no page images recorded for {path.name}; run extract first"
        ) from error
    transcript_path = Path(transcript).resolve()
    if not transcript_path.is_file():
        raise RunError(f"transcript not found: {transcript}")
    # Hosts on Windows may save the transcript as UTF-16 or GBK.
    pages = _transcript_pages(
        _normalize_newlines(_decode_text(transcript_path.read_bytes())), path.name
    )
    image_pages = cast(list[int], meta.get("image_pages") or [])
    raw_ocr = meta.get("ocr_text")
    ocr_text = cast(dict[str, str], raw_ocr) if isinstance(raw_ocr, dict) else {}
    anchors = {int(page): _digits_only(text) for page, text in ocr_text.items()}
    mismatches: list[dict[str, Any]] = []
    rechecked: list[dict[str, Any]] = []
    checked = 0
    for page in sorted(pages):
        anchor = anchors.get(page)
        if anchor is None:
            continue
        for line in pages[page]:
            if UNCLEAR_MARK in line:
                continue
            folded = _PAGE_REF.sub("", unicodedata.normalize("NFKC", line))
            for match in _NUMBER.finditer(folded):
                number = match.group(0).replace(",", "")
                checked += 1
                if _in_anchor(number, anchor):
                    continue
                item = {"page": page, "number": number, "line": line.strip()}
                (rechecked if RECHECKED_MARK in line else mismatches).append(item)
    missing_pages = [page for page in image_pages if page not in pages]
    unchecked_pages = [page for page in image_pages if page not in anchors]
    payload: dict[str, Any] = {
        "checked": checked,
        "mismatches": mismatches,
        "rechecked": rechecked,
        "missing_pages": missing_pages,
        "unchecked_pages": unchecked_pages,
    }
    if meta.get("ocr_status") != "ok":
        payload["reason"] = "本机 OCR 不可用，无法核对数字"
        return payload, 2
    if missing_pages or mismatches:
        payload["reason"] = (
            "转写稿缺页" if missing_pages else "转写稿数字与 OCR 不一致，需回看图片"
        )
        return payload, 2
    if unchecked_pages:
        payload["reason"] = "部分图片页没有 OCR 结果，这些页的数字无法核对"
        return payload, 2
    return payload, 0


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise RunError(f"usage: {message}")


def main(argv: list[str]) -> int:
    try:
        parser = _Parser(prog="ic.py extract")
        parser.add_argument("--run", required=True)
        parser.add_argument("--file", required=True)
        parser.add_argument("--verify", metavar="TRANSCRIPT")
        args = parser.parse_args(argv)
        if args.verify:
            payload, code = verify_transcript(args.run, args.file, args.verify)
        else:
            payload, code = extract_file(args.run, args.file), 0
    except RunError as error:
        print(json.dumps({"error": str(error), **error.extra}, ensure_ascii=False))
        return error.code
    except OSError as error:
        print(
            json.dumps(
                {"error": f"{type(error).__name__}: {error}"}, ensure_ascii=False
            )
        )
        return 1
    print(json.dumps(payload, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
