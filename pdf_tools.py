import io
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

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


async def pdf_to_audio_reader(
    pdf_path: Path,
    voice_key: str = "es_mx_mujer",
    rate: str = "+0%",
    use_ocr: bool = True,
    start_page: int = 1,
    end_page: int = 10,
) -> Tuple[bytes, int, List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Generate neural MP3 audio + exact per-line AND per-word PDF bounding boxes & timestamps
    for any page range (up to 15 pages per batch).
    Returns (mp3_bytes, total_pdf_pages, pages_info, segments).
    """
    pages_info: List[Dict[str, Any]] = []
    raw_lines: List[Dict[str, Any]] = []
    total_chars = 0
    char_limit = 14000

    with fitz.open(str(pdf_path)) as doc:
        total_pdf_pages = len(doc)
        sp = max(1, min(total_pdf_pages, int(start_page or 1)))
        ep = max(sp, min(total_pdf_pages, int(end_page or sp + 9)))
        if ep - sp + 1 > 15:
            ep = sp + 14

        for page_num in range(sp, ep + 1):
            page = doc[page_num - 1]
            pages_info.append(
                {
                    "page": page_num,
                    "width": round(page.rect.width, 2),
                    "height": round(page.rect.height, 2),
                }
            )
            if total_chars >= char_limit:
                continue

            page_lines: List[Dict[str, Any]] = []
            raw_words = page.get_text("words")  # (x0, y0, x1, y1, word, block_no, line_no, word_no)
            if raw_words:
                grouped: Dict[Tuple[int, int], List[Any]] = {}
                for w in raw_words:
                    key = (int(w[5]), int(w[6]))
                    grouped.setdefault(key, []).append(w)
                for _, wlist in grouped.items():
                    wlist.sort(key=lambda item: item[7])
                    txt = " ".join(str(w[4]).strip() for w in wlist if str(w[4]).strip()).strip()
                    if not txt:
                        continue
                    lx0 = min(w[0] for w in wlist)
                    ly0 = min(w[1] for w in wlist)
                    lx1 = max(w[2] for w in wlist)
                    ly1 = max(w[3] for w in wlist)
                    word_boxes = [
                        {
                            "x0": round(w[0], 2),
                            "y0": round(w[1], 2),
                            "x1": round(w[2], 2),
                            "y1": round(w[3], 2),
                            "text": str(w[4]).strip(),
                        }
                        for w in wlist
                        if str(w[4]).strip()
                    ]
                    page_lines.append(
                        {
                            "page": page_num,
                            "x0": round(lx0, 2),
                            "y0": round(ly0, 2),
                            "x1": round(lx1, 2),
                            "y1": round(ly1, 2),
                            "text": txt,
                            "word_boxes": word_boxes,
                        }
                    )
                page_lines.sort(key=lambda r: (round(r["y0"] / 8), r["x0"]))

            if not page_lines and use_ocr:
                engine = get_ocr_engine()
                pix = page.get_pixmap(dpi=160, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                ib = io.BytesIO()
                img.save(ib, format="PNG")
                res, _ = engine(ib.getvalue())
                if res:
                    sx = page.rect.width / pix.width
                    sy = page.rect.height / pix.height
                    for item in res:
                        box, txt = item[0], " ".join(str(item[1]).split()).strip()
                        if not txt:
                            continue
                        xs = [pt[0] for pt in box]
                        ys = [pt[1] for pt in box]
                        lx0, ly0, lx1, ly1 = min(xs) * sx, min(ys) * sy, max(xs) * sx, max(ys) * sy
                        # Estimate horizontal slices per word across OCR line
                        tokens = txt.split()
                        total_len = sum(len(t) for t in tokens) + max(0, len(tokens) - 1) or 1
                        cur_x = lx0
                        line_w = max(1.0, lx1 - lx0)
                        word_boxes = []
                        for tok in tokens:
                            tw = line_w * (len(tok) / total_len)
                            word_boxes.append(
                                {
                                    "x0": round(cur_x, 2),
                                    "y0": round(ly0, 2),
                                    "x1": round(cur_x + tw, 2),
                                    "y1": round(ly1, 2),
                                    "text": tok,
                                }
                            )
                            cur_x += tw + (line_w / total_len)
                        page_lines.append(
                            {
                                "page": page_num,
                                "x0": round(lx0, 2),
                                "y0": round(ly0, 2),
                                "x1": round(lx1, 2),
                                "y1": round(ly1, 2),
                                "text": txt,
                                "word_boxes": word_boxes,
                            }
                        )
                    page_lines.sort(key=lambda r: (round(r["y0"] / 8), r["x0"]))

            for ln in page_lines:
                if total_chars + len(ln["text"]) > char_limit:
                    break
                raw_lines.append(ln)
                total_chars += len(ln["text"]) + 1

    if not raw_lines:
        raise ValueError("No se encontró texto legible en ese rango de páginas.")

    full_text = " ".join(ln["text"] for ln in raw_lines)
    voice = VOICE_OPTIONS.get(voice_key, VOICE_OPTIONS["es_mx_mujer"])
    allowed_rates = {"-20%", "-10%", "+0%", "+10%", "+20%", "+35%"}
    safe_rate = rate if rate in allowed_rates else "+0%"

    audio_chunks: List[bytes] = []
    word_events: List[Tuple[float, float]] = []

    comm = edge_tts.Communicate(full_text, voice, rate=safe_rate, boundary="WordBoundary")
    async for chunk in comm.stream():
        ctype = chunk.get("type")
        if ctype == "audio":
            audio_chunks.append(chunk["data"])
        elif ctype == "WordBoundary":
            start_s = float(chunk.get("offset", 0)) / 10_000_000.0
            dur_s = float(chunk.get("duration", 0)) / 10_000_000.0
            word_events.append((start_s, start_s + max(0.05, dur_s)))

    mp3_bytes = b"".join(audio_chunks)
    if not mp3_bytes:
        raise ValueError("No se pudo generar el audio del documento.")

    # Align word boundaries directly to each word box inside each line
    total_word_boxes = sum(max(1, len(ln["word_boxes"])) for ln in raw_lines) or 1
    total_events = len(word_events)

    segments: List[Dict[str, Any]] = []
    cum_w = 0
    for ln in raw_lines:
        wboxes = ln.get("word_boxes") or [
            {"x0": ln["x0"], "y0": ln["y0"], "x1": ln["x1"], "y1": ln["y1"], "text": ln["text"]}
        ]
        words_timed: List[Dict[str, Any]] = []
        if total_events > 0:
            for wb in wboxes:
                ev_idx = min(
                    total_events - 1,
                    int(round((cum_w / total_word_boxes) * total_events)),
                )
                ws, we = word_events[ev_idx]
                words_timed.append({**wb, "start": round(ws, 3), "end": round(we, 3)})
                cum_w += 1
            t0 = words_timed[0]["start"]
            t1 = max(t0 + 0.12, words_timed[-1]["end"])
        else:
            est_total = max(1.0, total_chars / 15.0)
            t0 = round((cum_w / total_word_boxes) * est_total, 3)
            cum_w += len(wboxes)
            t1 = round((cum_w / total_word_boxes) * est_total, 3)
            step = max(0.05, (t1 - t0) / max(1, len(wboxes)))
            for j, wb in enumerate(wboxes):
                words_timed.append({**wb, "start": round(t0 + j * step, 3), "end": round(t0 + (j + 1) * step, 3)})

        segments.append(
            {
                "page": ln["page"],
                "x0": ln["x0"],
                "y0": ln["y0"],
                "x1": ln["x1"],
                "y1": ln["y1"],
                "text": ln["text"],
                "start": t0,
                "end": t1,
                "words": words_timed,
            }
        )

    return mp3_bytes, total_pdf_pages, pages_info, segments


_STOPWORDS = {
    "de", "la", "que", "el", "en", "y", "a", "los", "del", "se", "las", "por", "un",
    "para", "con", "no", "una", "su", "al", "lo", "como", "mas", "más", "pero", "sus",
    "le", "ya", "o", "este", "si", "sí", "porque", "esta", "está", "entre", "cuando",
    "muy", "sin", "sobre", "tambien", "también", "me", "hasta", "hay", "donde", "quien",
    "desde", "todo", "nos", "durante", "todos", "uno", "les", "ni", "contra", "otros",
    "ese", "eso", "ante", "ellos", "e", "esto", "mí", "antes", "algunos", "qué", "unos",
    "yo", "otro", "otras", "otra", "él", "tanto", "esa", "estos", "mucho", "quienes",
    "nada", "muchos", "cual", "poco", "ella", "estar", "estas", "algunas", "algo", "nosotros",
    "the", "and", "to", "of", "in", "is", "for", "that", "on", "with", "as", "are", "it",
    "be", "by", "this", "from", "or", "an", "at", "was", "have", "not", "but", "we", "you",
}


def summarize_pdf(pdf_bytes: bytes, num_points: int = 6, use_ocr: bool = True) -> Dict[str, Any]:
    """Extract key bullet points and reading stats from a PDF (digital or scanned with OCR)."""
    text = extract_pdf_text_for_speech(pdf_bytes, max_pages=15, use_ocr=use_ocr)
    if not text:
        raise ValueError("No se encontró texto legible en el PDF.")

    words_all = re.findall(r"[A-Za-zÁÉÍÓÚáéíóúÑñÜü0-9]+", text)
    word_count = len(words_all)
    reading_minutes = max(1, round(word_count / 200))

    # Split into clean sentences
    raw_sents = re.split(r"(?<=[.!?])\s+", text)
    sents = [s.strip() for s in raw_sents if 35 <= len(s.strip()) <= 360]
    if not sents:
        sents = [text[:300]]

    # Word frequency scoring
    freqs: Dict[str, int] = {}
    for w in words_all:
        wl = w.lower()
        if len(wl) > 2 and wl not in _STOPWORDS:
            freqs[wl] = freqs.get(wl, 0) + 1
    max_f = max(freqs.values()) if freqs else 1

    scored = []
    for idx, s in enumerate(sents):
        sw = re.findall(r"[A-Za-zÁÉÍÓÚáéíóúÑñÜü0-9]+", s.lower())
        if not sw:
            continue
        score = sum(freqs.get(w, 0) / max_f for w in sw if w not in _STOPWORDS) / (len(sw) ** 0.65)
        # Slight boost for opening sentences
        if idx < 3:
            score *= 1.15
        scored.append((score, idx, s))

    k = max(3, min(12, int(num_points or 6)))
    top = sorted(scored, key=lambda x: x[0], reverse=True)[:k]
    top.sort(key=lambda x: x[1])  # Keep original document order

    return {
        "points": [s for _, _, s in top],
        "word_count": word_count,
        "reading_minutes": reading_minutes,
    }


def _translate_chunk(text: str, target_lang: str) -> str:
    """Translate text using GoogleTranslator with automatic MyMemory fallback (free, no API key)."""
    from deep_translator import GoogleTranslator, MyMemoryTranslator

    try:
        res = GoogleTranslator(source="auto", target=target_lang).translate(text)
        if res:
            return res
    except Exception:
        pass

    # Fallback: MyMemory free REST API (chunks <= 450 chars)
    # Map short codes to locale pairs expected by MyMemory
    mm_map = {"es": "es-ES", "en": "en-US", "fr": "fr-FR", "pt": "pt-BR", "de": "de-DE", "it": "it-IT"}
    src_guess = "en-US" if target_lang != "en" else "es-ES"
    tgt = mm_map.get(target_lang, "es-ES")
    mm = MyMemoryTranslator(source=src_guess, target=tgt)

    out_parts: List[str] = []
    # Split cleanly on sentences / 420-char windows
    sents = re.split(r"(?<=[.!?])\s+", text)
    buf = ""
    for s in sents:
        if len(buf) + len(s) + 1 <= 430:
            buf = f"{buf} {s}".strip()
        else:
            if buf:
                out_parts.append(mm.translate(buf) or buf)
            buf = s[:430]
    if buf:
        out_parts.append(mm.translate(buf) or buf)
    return " ".join(out_parts)


def translate_pdf_to_docx(
    pdf_bytes: bytes,
    target_lang: str = "es",
    use_ocr: bool = True,
    max_pages: int = 8,
) -> Tuple[str, bytes]:
    """Translate PDF text to target_lang and build an editable Word .docx file."""
    allowed_langs = {"es", "en", "fr", "pt", "de", "it"}
    lang = target_lang if target_lang in allowed_langs else "es"

    word_doc = Document()
    preview_chunks: List[str] = []

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        limit = min(len(doc), max_pages)
        for idx in range(limit):
            if idx > 0:
                word_doc.add_page_break()
            page = doc[idx]
            page_text = page.get_text("text").strip()
            if not page_text and use_ocr:
                engine = get_ocr_engine()
                pix = page.get_pixmap(dpi=160, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                ib = io.BytesIO()
                img.save(ib, format="PNG")
                res, _ = engine(ib.getvalue())
                if res:
                    res.sort(key=lambda it: (min(p[1] for p in it[0]), min(p[0] for p in it[0])))
                    page_text = "\n".join(str(it[1]).strip() for it in res if str(it[1]).strip())

            if not page_text:
                continue

            paras = [p.strip() for p in re.split(r"\n{2,}", page_text) if p.strip()]
            if len(paras) == 1 and len(paras[0]) > 3000:
                paras = [paras[0][i : i + 2800] for i in range(0, len(paras[0]), 2800)]

            translated_page: List[str] = []
            for para in paras:
                clean_p = " ".join(para.split())
                if not clean_p:
                    continue
                if len(clean_p) > 3500:
                    clean_p = clean_p[:3500]
                tr = _translate_chunk(clean_p, lang)
                word_doc.add_paragraph(tr)
                translated_page.append(tr)

            if translated_page:
                preview_chunks.append(f"--- Página {idx + 1} ---\n" + "\n\n".join(translated_page))

    if not preview_chunks:
        raise ValueError("No se encontró texto legible para traducir en el PDF.")

    out = io.BytesIO()
    word_doc.save(out)
    return "\n\n".join(preview_chunks), out.getvalue()
