import base64
import io
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pymupdf as fitz  # PyMuPDF
from PIL import Image, ImageFont

# Lazy-loaded RapidOCR instance so startup is instant
_ocr_engine = None
_system_fonts_cache: Optional[Dict[str, Dict[str, str]]] = None


def get_ocr_engine():
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr_engine = RapidOCR()
    return _ocr_engine


def get_system_fonts() -> Dict[str, Dict[str, str]]:
    """
    Scan Windows, Linux, and macOS font directories once and return:
    { "Garamond": {"regular": ".../GARA.TTF", "bold": "...", "italic": "...", "bold_italic": "..."}, ... }
    """
    global _system_fonts_cache
    if _system_fonts_cache is not None:
        return _system_fonts_cache

    font_dirs = [
        Path("C:/Windows/Fonts"),
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        Path.home() / ".local" / "share" / "fonts",
        Path("/System/Library/Fonts"),
    ]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        user_fonts = Path(local_app) / "Microsoft" / "Windows" / "Fonts"
        if user_fonts.exists():
            font_dirs.append(user_fonts)

    catalog: Dict[str, Dict[str, str]] = {}

    for fdir in font_dirs:
        if not fdir.exists():
            continue
        for fp in sorted(fdir.rglob("*")):
            if not fp.is_file() or fp.suffix.lower() not in (".ttf", ".otf"):
                continue
            try:
                f = ImageFont.truetype(str(fp), 16)
                fam, style = f.getname()
                if not fam:
                    continue
                fam = fam.strip()
                style_l = (style or "Regular").lower()
                is_bold = any(k in style_l for k in ("bold", "semibold", "demi", "black", "heavy"))
                is_italic = any(k in style_l for k in ("italic", "oblique", "slanted"))

                if is_bold and is_italic:
                    slot = "bold_italic"
                elif is_bold:
                    slot = "bold"
                elif is_italic:
                    slot = "italic"
                else:
                    slot = "regular"

                entry = catalog.setdefault(fam, {})
                # Prefer standard regular/bold over narrow/condensed variants if already populated
                is_narrow = any(k in style_l for k in ("narrow", "condensed", "light", "compressed"))
                if slot not in entry or (not is_narrow and "narrow" in Path(entry[slot]).name.lower()):
                    entry[slot] = str(fp)
            except Exception:
                continue

    # Ensure every family has at least a fallback 'regular' path
    for fam, variants in catalog.items():
        if "regular" not in variants:
            variants["regular"] = next(iter(variants.values()))

    _system_fonts_cache = dict(sorted(catalog.items(), key=lambda kv: kv[0].lower()))
    return _system_fonts_cache


def list_font_families() -> List[Dict[str, Any]]:
    fonts = get_system_fonts()
    out = []
    for fam, variants in fonts.items():
        out.append(
            {
                "family": fam,
                "has_bold": "bold" in variants,
                "has_italic": "italic" in variants,
            }
        )
    return out


# Helpful aliases for famous book/PDF fonts -> closest standard Windows font
PDF_FONT_ALIASES = {
    "sabon": ["Garamond", "EB Garamond", "Book Antiqua", "Liberation Serif", "Georgia", "Times New Roman"],
    "garamond": ["Garamond", "EB Garamond", "Book Antiqua", "Liberation Serif", "Georgia", "Times New Roman"],
    "minion": ["Garamond", "EB Garamond", "Book Antiqua", "Liberation Serif", "Georgia", "Times New Roman"],
    "palatino": ["Palatino Linotype", "Book Antiqua", "Liberation Serif", "Georgia", "Times New Roman"],
    "bembo": ["Garamond", "EB Garamond", "Book Antiqua", "Liberation Serif", "Times New Roman"],
    "caslon": ["Garamond", "EB Garamond", "Baskerville Old Face", "Liberation Serif", "Times New Roman"],
    "baskerville": ["Baskerville Old Face", "EB Garamond", "Liberation Serif", "Georgia", "Times New Roman"],
    "bodoni": ["Bodoni MT", "Liberation Serif", "Georgia", "Times New Roman"],
    "times": ["Times New Roman", "Liberation Serif", "DejaVu Serif", "Georgia"],
    "helvetica": ["Arial", "Liberation Sans", "DejaVu Sans", "Calibri"],
    "futura": ["Century Gothic", "Liberation Sans", "DejaVu Sans", "Arial"],
    "avenir": ["Century Gothic", "Liberation Sans", "DejaVu Sans", "Arial"],
    "frutiger": ["Segoe UI", "Liberation Sans", "DejaVu Sans", "Arial"],
    "myriad": ["Calibri", "Liberation Sans", "DejaVu Sans", "Arial"],
    "courier": ["Courier New", "Liberation Mono", "DejaVu Sans Mono", "Consolas"],
    "consolas": ["Consolas", "Liberation Mono", "DejaVu Sans Mono", "Courier New"],
    "cambria": ["Cambria", "Liberation Serif", "Georgia", "Times New Roman"],
    "calibri": ["Calibri", "Liberation Sans", "DejaVu Sans", "Arial"],
    "georgia": ["Georgia", "Liberation Serif", "DejaVu Serif", "Times New Roman"],
    "verdana": ["Verdana", "DejaVu Sans", "Liberation Sans", "Arial"],
}


def match_pdf_font(pdf_font_name: str, flags: int) -> Tuple[str, bool, bool]:
    """Match a PDF span's font name and flags to the closest installed Windows font + bold/italic."""
    fonts = get_system_fonts()
    raw = (pdf_font_name or "").strip()
    # Strip subset prefix like "XNDYQL+"
    if "+" in raw:
        raw = raw.split("+", 1)[1]
    raw_l = raw.lower()

    is_bold = bool(flags & 16) or any(
        k in raw_l for k in ("bold", "semibold", "demi", "black", "heavy")
    )
    is_italic = bool(flags & 2) or any(k in raw_l for k in ("italic", "oblique", "slanted"))
    is_mono = bool(flags & 8) or any(k in raw_l for k in ("mono", "courier", "consolas", "code"))
    is_serif = bool(flags & 4) or any(
        k in raw_l for k in ("serif", "times", "garamond", "sabon", "georgia", "palatino", "minion", "cambria", "book", "baskerville", "bodoni")
    )

    # 1. Exact or normalized match against installed Windows font families
    clean_base = re.sub(r"[-_,].*$", "", raw_l)
    clean_alnum = re.sub(r"[^a-z0-9]", "", clean_base)
    for fam in fonts:
        fam_alnum = re.sub(r"[^a-z0-9]", "", fam.lower())
        if fam_alnum and (fam_alnum == clean_alnum or fam_alnum in clean_alnum or clean_alnum in fam_alnum):
            if len(fam_alnum) >= 4:
                return fam, is_bold, is_italic

    # 2. Known typographic aliases (e.g. Sabon -> Garamond / Book Antiqua)
    for key, candidates in PDF_FONT_ALIASES.items():
        if key in raw_l:
            for cand in candidates:
                if cand in fonts:
                    return cand, is_bold, is_italic

    # 3. Fallback by PDF font category flags
    if is_mono:
        for cand in ("Courier New", "Consolas", "Liberation Mono", "DejaVu Sans Mono"):
            if cand in fonts:
                return cand, is_bold, is_italic
    if is_serif:
        for cand in ("Garamond", "EB Garamond", "Book Antiqua", "Georgia", "Times New Roman", "Liberation Serif", "DejaVu Serif"):
            if cand in fonts:
                return cand, is_bold, is_italic
    for cand in ("Arial", "Calibri", "Segoe UI", "Liberation Sans", "DejaVu Sans"):
        if cand in fonts:
            return cand, is_bold, is_italic

    first_fam = next(iter(fonts), "Arial")
    return first_fam, is_bold, is_italic


def hex_to_rgb01(hex_color: str) -> Tuple[float, float, float]:
    h = (hex_color or "#000000").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (0.0, 0.0, 0.0)
    try:
        r = int(h[0:2], 16) / 255.0
        g = int(h[2:4], 16) / 255.0
        b = int(h[4:6], 16) / 255.0
        return (r, g, b)
    except ValueError:
        return (0.0, 0.0, 0.0)


def rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, int(rgb[0]))),
        max(0, min(255, int(rgb[1]))),
        max(0, min(255, int(rgb[2]))),
    )


def sample_bg_color(img: Image.Image, x0: int, y0: int, x1: int, y1: int) -> str:
    """Sample median border color around a box so masks blend with scanned paper."""
    w, h = img.size
    pad = 2
    rx0 = max(0, x0 - pad)
    ry0 = max(0, y0 - pad)
    rx1 = min(w - 1, x1 + pad)
    ry1 = min(h - 1, y1 + pad)

    pixels = []
    step_x = max(1, (rx1 - rx0) // 12)
    for x in range(rx0, rx1 + 1, step_x):
        pixels.append(img.getpixel((x, ry0)))
        pixels.append(img.getpixel((x, ry1)))
    step_y = max(1, (ry1 - ry0) // 6)
    for y in range(ry0, ry1 + 1, step_y):
        pixels.append(img.getpixel((rx0, y)))
        pixels.append(img.getpixel((rx1, y)))

    if not pixels:
        return "#ffffff"

    rs = sorted(p[0] for p in pixels)
    gs = sorted(p[1] for p in pixels)
    bs = sorted(p[2] for p in pixels)
    mid = len(pixels) // 2
    return rgb_to_hex((rs[mid], gs[mid], bs[mid]))


def get_pdf_info(pdf_path: Path) -> Dict[str, Any]:
    with fitz.open(str(pdf_path)) as doc:
        pages = []
        for idx in range(len(doc)):
            page = doc[idx]
            rect = page.rect
            has_text = bool(page.get_text("text").strip())
            pages.append(
                {
                    "page": idx + 1,
                    "width": round(rect.width, 2),
                    "height": round(rect.height, 2),
                    "has_native_text": has_text,
                }
            )
        return {"page_count": len(doc), "pages": pages}


def render_page_png(pdf_path: Path, page_num: int, dpi: int = 150) -> bytes:
    with fitz.open(str(pdf_path)) as doc:
        page = doc[page_num - 1]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        return pix.tobytes("png")


def extract_native_blocks(pdf_path: Path, page_num: int) -> List[Dict[str, Any]]:
    """Extract existing digital text lines with bounding boxes and matched system fonts."""
    blocks_out: List[Dict[str, Any]] = []
    with fitz.open(str(pdf_path)) as doc:
        page = doc[page_num - 1]
        pix = page.get_pixmap(dpi=100, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        sx = pix.width / page.rect.width
        sy = pix.height / page.rect.height

        text_dict = page.get_text("dict")
        for b in text_dict.get("blocks", []):
            if b.get("type") != 0:
                continue
            for line in b.get("lines", []):
                spans = line.get("spans", [])
                if not spans:
                    continue
                text = "".join(s.get("text", "") for s in spans).strip()
                if not text:
                    continue
                x0, y0, x1, y1 = line["bbox"]
                # Pick dominant span (longest text) for font style & color
                dominant = max(spans, key=lambda s: len(s.get("text", "")))
                total_len = sum(len(s.get("text", "")) for s in spans) or 1
                font_size = sum(
                    s.get("size", 11.0) * len(s.get("text", "")) for s in spans
                ) / total_len

                raw_font = dominant.get("font", "")
                flags = int(dominant.get("flags", 0))
                matched_family, is_bold, is_italic = match_pdf_font(raw_font, flags)

                color_int = dominant.get("color", 0)
                r = (color_int >> 16) & 255
                g = (color_int >> 8) & 255
                b_c = color_int & 255
                bg_hex = sample_bg_color(
                    img, int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy)
                )
                blocks_out.append(
                    {
                        "id": f"nat_{page_num}_{uuid.uuid4().hex[:8]}",
                        "page": page_num,
                        "text": text,
                        "original_text": text,
                        "x0": round(x0, 2),
                        "y0": round(y0, 2),
                        "x1": round(x1, 2),
                        "y1": round(y1, 2),
                        "orig_x0": round(x0, 2),
                        "orig_y0": round(y0, 2),
                        "orig_x1": round(x1, 2),
                        "orig_y1": round(y1, 2),
                        "font_size": round(max(6.0, min(72.0, font_size)), 1),
                        "font_family": matched_family,
                        "original_font": raw_font,
                        "bold": is_bold,
                        "italic": is_italic,
                        "color": rgb_to_hex((r, g, b_c)),
                        "bg_color": bg_hex,
                        "confidence": 1.0,
                        "source": "native",
                        "edited": False,
                        "deleted": False,
                        "is_new": False,
                    }
                )
    return blocks_out


def run_ocr_on_page(pdf_path: Path, page_num: int, dpi: int = 200) -> List[Dict[str, Any]]:
    """Run local RapidOCR on a PDF page rendered at high DPI and return normalized blocks."""
    engine = get_ocr_engine()
    blocks_out: List[Dict[str, Any]] = []

    with fitz.open(str(pdf_path)) as doc:
        page = doc[page_num - 1]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        result, _ = engine(buf.getvalue())

        if not result:
            return blocks_out

        scale_x = page.rect.width / pix.width
        scale_y = page.rect.height / pix.height

        for item in result:
            box, text, score = item[0], str(item[1]).strip(), float(item[2])
            if not text:
                continue
            xs = [pt[0] for pt in box]
            ys = [pt[1] for pt in box]
            px0, py0, px1, py1 = min(xs), min(ys), max(xs), max(ys)

            x0 = px0 * scale_x
            y0 = py0 * scale_y
            x1 = px1 * scale_x
            y1 = py1 * scale_y

            box_h = max(6.0, y1 - y0)
            est_font_size = round(max(6.0, min(72.0, box_h * 0.78)), 1)
            bg_hex = sample_bg_color(img, int(px0), int(py0), int(px1), int(py1))

            blocks_out.append(
                {
                    "id": f"ocr_{page_num}_{uuid.uuid4().hex[:8]}",
                    "page": page_num,
                    "text": text,
                    "original_text": text,
                    "x0": round(x0, 2),
                    "y0": round(y0, 2),
                    "x1": round(x1, 2),
                    "y1": round(y1, 2),
                    "orig_x0": round(x0, 2),
                    "orig_y0": round(y0, 2),
                    "orig_x1": round(x1, 2),
                    "orig_y1": round(y1, 2),
                    "font_size": est_font_size,
                    "font_family": "Arial",
                    "original_font": "",
                    "bold": False,
                    "italic": False,
                    "color": "#111111",
                    "bg_color": bg_hex,
                    "confidence": round(score, 3),
                    "source": "ocr",
                    "edited": False,
                    "deleted": False,
                    "is_new": False,
                }
            )

    blocks_out.sort(key=lambda b: (round(b["y0"] / 8), b["x0"]))
    return blocks_out


def _resolve_font(family: str, bold: bool = False, italic: bool = False) -> Tuple[str, Optional[str]]:
    """Resolve any installed Windows font family + bold/italic to a PyMuPDF fontname & fontfile."""
    fonts = get_system_fonts()
    # Legacy shorthand support
    legacy = {"sans": "Arial", "serif": "Times New Roman", "mono": "Courier New"}
    fam = legacy.get(family, family)

    variants = fonts.get(fam)
    if not variants:
        # Case-insensitive fallback
        fam_l = (fam or "").lower()
        for k, v in fonts.items():
            if k.lower() == fam_l:
                fam = k
                variants = v
                break

    if variants:
        if bold and italic:
            path = variants.get("bold_italic") or variants.get("bold") or variants.get("italic") or variants.get("regular")
            suffix = "bi"
        elif bold:
            path = variants.get("bold") or variants.get("regular")
            suffix = "b"
        elif italic:
            path = variants.get("italic") or variants.get("regular")
            suffix = "i"
        else:
            path = variants.get("regular")
            suffix = "r"

        if path and os.path.exists(path):
            safe_id = re.sub(r"[^a-zA-Z0-9]", "", fam)[:24] or "font"
            return f"sys_{safe_id}_{suffix}", path

    # Base-14 fallback
    if bold and italic:
        return "hebi", None
    if bold:
        return "hebo", None
    if italic:
        return "heit", None
    return "helv", None


def export_edited_pdf(
    pdf_path: Path,
    blocks_by_page: Dict[str, List[Dict[str, Any]]],
    make_searchable: bool = True,
    signatures_by_page: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> bytes:
    """Apply all user edits, deletions, additions, signatures, and invisible OCR layer."""
    signatures_by_page = signatures_by_page or {}
    with fitz.open(str(pdf_path)) as doc:
        all_pages = set(blocks_by_page.keys()) | set(signatures_by_page.keys())
        for page_str in all_pages:
            blocks = blocks_by_page.get(page_str, [])
            sigs = signatures_by_page.get(page_str, [])
            page_idx = int(page_str) - 1
            if page_idx < 0 or page_idx >= len(doc):
                continue
            page = doc[page_idx]
            registered_fonts = set()

            # 1. Remove native text under edited/deleted native blocks using redaction
            needs_redact = False
            for b in blocks:
                if not b.get("is_new") and (b.get("edited") or b.get("deleted")):
                    if b.get("source") == "native":
                        orig_rect = fitz.Rect(
                            b.get("orig_x0", b["x0"]),
                            b.get("orig_y0", b["y0"]),
                            b.get("orig_x1", b["x1"]),
                            b.get("orig_y1", b["y1"]),
                        )
                        page.add_redact_annot(orig_rect, fill=None)
                        needs_redact = True
            if needs_redact:
                page.apply_redactions(
                    images=fitz.PDF_REDACT_IMAGE_NONE,
                    graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                )

            # 2. Draw background masks for edited or deleted blocks (covers scanned ink cleanly)
            for b in blocks:
                if not b.get("is_new") and (b.get("edited") or b.get("deleted")):
                    bg_color = b.get("bg_color", "#ffffff")
                    if bg_color and bg_color.lower() != "transparent":
                        pad = 2.0
                        orig_rect = fitz.Rect(
                            b.get("orig_x0", b["x0"]) - pad,
                            b.get("orig_y0", b["y0"]) - pad,
                            b.get("orig_x1", b["x1"]) + pad,
                            b.get("orig_y1", b["y1"]) + pad,
                        )
                        rgb_bg = hex_to_rgb01(bg_color)
                        page.draw_rect(orig_rect, color=rgb_bg, fill=rgb_bg, overlay=True)

            # 3. Draw new / edited visible text (and opaque cover/eraser boxes), or invisible searchable OCR text
            for b in blocks:
                if b.get("deleted"):
                    continue
                rect = fitz.Rect(b["x0"], b["y0"], b["x1"], b["y1"])
                text = b.get("text", "")

                if b.get("is_new") and b.get("bg_color") not in (None, "", "transparent"):
                    rgb_bg = hex_to_rgb01(b["bg_color"])
                    page.draw_rect(rect, color=rgb_bg, fill=rgb_bg, overlay=True)

                if not text.strip():
                    continue

                font_family = b.get("font_family", "Arial")
                is_bold = bool(b.get("bold", False))
                is_italic = bool(b.get("italic", False))
                font_name, font_file = _resolve_font(font_family, is_bold, is_italic)
                if font_file and font_name not in registered_fonts:
                    page.insert_font(fontname=font_name, fontfile=font_file)
                    registered_fonts.add(font_name)

                font_size = float(b.get("font_size", 11.0))

                if b.get("edited") or b.get("is_new"):
                    color_rgb = hex_to_rgb01(b.get("color", "#111111"))
                    draw_rect = fitz.Rect(
                        rect.x0,
                        rect.y0,
                        max(rect.x1 + 4, rect.x0 + 20),
                        max(rect.y1 + font_size * 0.4, rect.y0 + font_size * 1.4),
                    )
                    rc = page.insert_textbox(
                        draw_rect,
                        text,
                        fontsize=font_size,
                        fontname=font_name,
                        color=color_rgb,
                        align=fitz.TEXT_ALIGN_LEFT,
                        overlay=True,
                    )
                    if rc < 0:
                        expanded = fitz.Rect(
                            draw_rect.x0,
                            draw_rect.y0,
                            max(draw_rect.x1, page.rect.width - 12),
                            min(page.rect.height - 12, draw_rect.y1 + font_size * 6),
                        )
                        page.insert_textbox(
                            expanded,
                            text,
                            fontsize=font_size,
                            fontname=font_name,
                            color=color_rgb,
                            align=fitz.TEXT_ALIGN_LEFT,
                            overlay=True,
                        )
                elif make_searchable and b.get("source") == "ocr":
                    baseline_y = rect.y1 - max(1.0, (rect.height - font_size) * 0.25)
                    page.insert_text(
                        fitz.Point(rect.x0, baseline_y),
                        text,
                        fontsize=font_size,
                        fontname=font_name,
                        render_mode=3,
                        overlay=True,
                    )

            # 4. Draw placed signatures (PNG data URLs)
            for sig in sigs:
                data_url = sig.get("data_url", "")
                if not data_url:
                    continue
                if "," in data_url:
                    b64_part = data_url.split(",", 1)[1]
                else:
                    b64_part = data_url
                try:
                    sig_bytes = base64.b64decode(b64_part)
                    sig_rect = fitz.Rect(sig["x0"], sig["y0"], sig["x1"], sig["y1"])
                    page.insert_image(sig_rect, stream=sig_bytes, keep_proportion=True, overlay=True)
                except Exception:
                    continue

        out = io.BytesIO()
        doc.save(out, garbage=3, deflate=True)
        return out.getvalue()
