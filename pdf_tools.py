import io
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List, Tuple

import edge_tts
import pymupdf as fitz
from docx import Document
from docx.shared import Pt
from PIL import Image, ImageOps

from ocr_engine import get_ocr_engine


def merge_pdfs(pdf_bytes_list: List[bytes]) -> bytes:
    """Combine multiple PDF byte streams into a single PDF."""
    out_doc = fitz.open()
    try:
        for raw in pdf_bytes_list:
            with fitz.open(stream=raw, filetype="pdf") as src:
                out_doc.insert_pdf(src)
        buf = io.BytesIO()
        out_doc.save(buf, garbage=3, deflate=True)
        return buf.getvalue()
    finally:
        out_doc.close()


def organize_pdf(pdf_path: Path, page_ops: List[Dict[str, int]]) -> bytes:
    """
    Reorder, filter (delete), or rotate pages from a PDF.
    page_ops: [{"page": 1, "rotation": 0}, {"page": 3, "rotation": 90}, ...]
    """
    if not page_ops:
        raise ValueError("Debes dejar al menos una página en el documento.")

    with fitz.open(str(pdf_path)) as src:
        out_doc = fitz.open()
        try:
            for op in page_ops:
                p_idx = int(op["page"]) - 1
                if p_idx < 0 or p_idx >= len(src):
                    continue
                out_doc.insert_pdf(src, from_page=p_idx, to_page=p_idx)
                rot = int(op.get("rotation", 0)) % 360
                if rot:
                    new_page = out_doc[-1]
                    new_page.set_rotation((new_page.rotation + rot) % 360)
            if len(out_doc) == 0:
                raise ValueError("No se seleccionó ninguna página válida.")
            buf = io.BytesIO()
            out_doc.save(buf, garbage=3, deflate=True)
            return buf.getvalue()
        finally:
            out_doc.close()


def compress_pdf(pdf_bytes: bytes, level: str = "medium") -> Tuple[bytes, int, int]:
    """
    Compress a PDF by re-encoding embedded raster images and applying lossless stream compression.
    Returns (compressed_bytes, original_size, compressed_size).
    """
    presets = {
        "low": (2000, 82),
        "medium": (1400, 62),
        "high": (960, 42),
    }
    max_dim, quality = presets.get(level, presets["medium"])
    orig_size = len(pdf_bytes)

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        processed_xrefs = set()
        for page in doc:
            for img_info in page.get_images(full=True):
                xref = img_info[0]
                if xref in processed_xrefs:
                    continue
                processed_xrefs.add(xref)
                try:
                    base = doc.extract_image(xref)
                    if not base or not base.get("image"):
                        continue
                    # Skip images with soft mask / transparency to preserve visual integrity
                    if base.get("smask", 0) > 0:
                        continue
                    img = Image.open(io.BytesIO(base["image"]))
                    if img.mode not in ("RGB", "L"):
                        img = img.convert("RGB")
                    w, h = img.size
                    if max(w, h) > max_dim:
                        scale = max_dim / float(max(w, h))
                        img = img.resize(
                            (max(1, int(w * scale)), max(1, int(h * scale))),
                            Image.Resampling.LANCZOS,
                        )
                    jb = io.BytesIO()
                    img.save(jb, format="JPEG", quality=quality, optimize=True)
                    new_bytes = jb.getvalue()
                    if len(new_bytes) < len(base["image"]):
                        page.replace_image(xref, stream=new_bytes)
                except Exception:
                    continue

        buf = io.BytesIO()
        doc.save(buf, garbage=4, deflate=True, clean=True)
        out_bytes = buf.getvalue()

    # Fallback: if re-encoding didn't shrink a pure-vector PDF, return lossless-only save
    if len(out_bytes) > orig_size:
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc2:
            buf2 = io.BytesIO()
            doc2.save(buf2, garbage=4, deflate=True)
            cand = buf2.getvalue()
            if len(cand) < len(out_bytes):
                out_bytes = cand

    return out_bytes, orig_size, len(out_bytes)


def images_to_pdf(image_bytes_list: List[bytes]) -> bytes:
    """Convert one or more JPG/PNG/WebP images into a single multi-page PDF."""
    out_doc = fitz.open()
    try:
        for raw in image_bytes_list:
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
            if img.mode != "RGB":
                img = img.convert("RGB")
            w_px, h_px = img.size
            # Scale page to a clean A4-like width (595pt) preserving aspect ratio
            page_w = 595.0
            page_h = page_w * (h_px / float(max(1, w_px)))
            page = out_doc.new_page(width=page_w, height=page_h)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=90, optimize=True)
            page.insert_image(page.rect, stream=buf.getvalue())
        out = io.BytesIO()
        out_doc.save(out, garbage=3, deflate=True)
        return out.getvalue()
    finally:
        out_doc.close()


def pdf_to_images_zip(pdf_bytes: bytes, fmt: str = "png", dpi: int = 150) -> bytes:
    """Render every page of a PDF as PNG or JPG and return a ZIP archive."""
    fmt_clean = "jpeg" if fmt.lower() in ("jpg", "jpeg") else "png"
    ext = "jpg" if fmt_clean == "jpeg" else "png"

    zip_buf = io.BytesIO()
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for idx, page in enumerate(doc, start=1):
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                if fmt_clean == "jpeg":
                    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    ib = io.BytesIO()
                    img.save(ib, format="JPEG", quality=90, optimize=True)
                    data = ib.getvalue()
                else:
                    data = pix.tobytes("png")
                zf.writestr(f"pagina_{idx:02d}.{ext}", data)
    return zip_buf.getvalue()


def pdf_to_docx(pdf_bytes: bytes, use_ocr: bool = True) -> bytes:
    """Convert a PDF (digital or scanned with automatic OCR) into an editable Word .docx file."""
    word = Document()
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for idx, page in enumerate(doc):
            if idx > 0:
                word.add_page_break()

            text_dict = page.get_text("dict")
            text_blocks = [b for b in text_dict.get("blocks", []) if b.get("type") == 0]
            has_text = any(
                "".join(s.get("text", "") for l in b.get("lines", []) for s in l.get("spans", [])).strip()
                for b in text_blocks
            )

            if has_text:
                for b in text_blocks:
                    lines_text = []
                    max_size = 0.0
                    is_bold = False
                    is_italic = False
                    for line in b.get("lines", []):
                        spans = line.get("spans", [])
                        lt = "".join(s.get("text", "") for s in spans).strip()
                        if lt:
                            lines_text.append(lt)
                        for s in spans:
                            max_size = max(max_size, float(s.get("size", 11.0)))
                            flags = int(s.get("flags", 0))
                            if flags & 16:
                                is_bold = True
                            if flags & 2:
                                is_italic = True
                    para_text = " ".join(lines_text).strip()
                    if not para_text:
                        continue
                    if max_size >= 16.0 and len(para_text) < 120:
                        word.add_heading(para_text, level=1 if max_size >= 20 else 2)
                    else:
                        p = word.add_paragraph()
                        run = p.add_run(para_text)
                        run.bold = is_bold
                        run.italic = is_italic
                        run.font.size = Pt(max(9.0, min(14.0, round(max_size, 1))))
            elif use_ocr:
                # Scanned page -> run RapidOCR automatically
                engine = get_ocr_engine()
                pix = page.get_pixmap(dpi=180, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                ib = io.BytesIO()
                img.save(ib, format="PNG")
                result, _ = engine(ib.getvalue())
                if result:
                    # Sort top-to-bottom
                    result.sort(key=lambda item: (min(pt[1] for pt in item[0]), min(pt[0] for pt in item[0])))
                    for item in result:
                        txt = str(item[1]).strip()
                        if txt:
                            word.add_paragraph(txt)

    out = io.BytesIO()
    word.save(out)
    return out.getvalue()


def protect_pdf(pdf_bytes: bytes, password: str) -> bytes:
    """Encrypt a PDF with AES-256 password protection."""
    pw = (password or "").strip()
    if not pw:
        raise ValueError("Ingresa una contraseña válida.")
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        if doc.is_encrypted:
            raise ValueError("Este PDF ya está protegido con contraseña.")
        buf = io.BytesIO()
        doc.save(
            buf,
            encryption=fitz.PDF_ENCRYPT_AES_256,
            user_pw=pw,
            owner_pw=pw,
            deflate=True,
            garbage=3,
        )
        return buf.getvalue()


def unlock_pdf(pdf_bytes: bytes, password: str) -> bytes:
    """Remove password protection from an encrypted PDF using the provided password."""
    pw = (password or "").strip()
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        if doc.is_encrypted:
            if not pw or not doc.authenticate(pw):
                raise ValueError("Contraseña incorrecta. Verifica la clave del PDF.")
        buf = io.BytesIO()
        doc.save(buf, encryption=fitz.PDF_ENCRYPT_NONE, deflate=True, garbage=3)
        return buf.getvalue()


VOICE_OPTIONS = {
    "es_mx_hombre": "es-MX-JorgeNeural",
    "es_mx_mujer": "es-MX-DaliaNeural",
    "es_es_mujer": "es-ES-ElviraNeural",
    "en_us_mujer": "en-US-AriaNeural",
}


def extract_pdf_text_for_speech(pdf_bytes: bytes, max_pages: int = 10, use_ocr: bool = True) -> str:
    """Extract readable text from a PDF (with optional OCR fallback for scanned pages)."""
    parts: List[str] = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        limit = min(len(doc), max_pages)
        for idx in range(limit):
            page = doc[idx]
            txt = page.get_text("text").strip()
            if not txt and use_ocr:
                engine = get_ocr_engine()
                pix = page.get_pixmap(dpi=160, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                ib = io.BytesIO()
                img.save(ib, format="PNG")
                res, _ = engine(ib.getvalue())
                if res:
                    res.sort(key=lambda it: (min(p[1] for p in it[0]), min(p[0] for p in it[0])))
                    txt = " ".join(str(it[1]).strip() for it in res if str(it[1]).strip())
            if txt:
                # Clean extra line breaks so speech flows naturally
                clean = " ".join(txt.split())
                parts.append(clean)
    full_text = "\n\n".join(parts).strip()
    # Cap length to keep synthesis fast on web servers (~12,000 chars ~ 12 min audio)
    return full_text[:12000]


async def pdf_to_audio_mp3(
    pdf_bytes: bytes,
    voice_key: str = "es_mx_mujer",
    rate: str = "+0%",
    use_ocr: bool = True,
) -> Tuple[bytes, int]:
    """Convert PDF text into natural neural MP3 audio. Returns (mp3_bytes, char_count)."""
    text = extract_pdf_text_for_speech(pdf_bytes, max_pages=10, use_ocr=use_ocr)
    if not text:
        raise ValueError("No se encontró texto legible en el PDF.")

    voice = VOICE_OPTIONS.get(voice_key, VOICE_OPTIONS["es_mx_mujer"])
    allowed_rates = {"-20%", "-10%", "+0%", "+10%", "+20%", "+35%"}
    safe_rate = rate if rate in allowed_rates else "+0%"

    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        comm = edge_tts.Communicate(text, voice, rate=safe_rate)
        await comm.save(str(tmp_path))
        return tmp_path.read_bytes(), len(text)
    finally:
        tmp_path.unlink(missing_ok=True)
