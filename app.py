import asyncio
import hashlib
import json
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ocr_engine import (
    export_edited_pdf,
    extract_native_blocks,
    get_pdf_info,
    list_font_families,
    render_page_png,
    run_ocr_on_page,
)
from pdf_tools import (
    compress_pdf,
    images_to_pdf,
    merge_pdfs,
    organize_pdf,
    pdf_to_audio_mp3,
    pdf_to_audio_reader,
    pdf_to_docx,
    pdf_to_images_zip,
    protect_pdf,
    summarize_pdf,
    translate_pdf_to_docx,
    unlock_pdf,
)

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR.mkdir(exist_ok=True)
DATA_DIR.mkdir(exist_ok=True)

FEEDBACK_FILE = DATA_DIR / "feedback.json"
STATS_FILE = DATA_DIR / "stats.json"
ADMIN_KEY = os.environ.get("ADMIN_KEY", "qdoc2026")

MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "25"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
UPLOAD_TTL_SECONDS = int(os.environ.get("UPLOAD_TTL_MINUTES", "30")) * 60

DOCS: Dict[str, Dict[str, Any]] = {}


def cleanup_expired_uploads() -> int:
    """Delete temporary uploaded PDFs and MP3s older than UPLOAD_TTL_SECONDS for user privacy."""
    now = time.time()
    removed = 0
    for ext in ("*.pdf", "*.mp3", "*.docx"):
        for fp in UPLOAD_DIR.glob(ext):
            try:
                age = now - fp.stat().st_mtime
                if age > UPLOAD_TTL_SECONDS:
                    fp.unlink(missing_ok=True)
                    DOCS.pop(fp.stem, None)
                    removed += 1
            except Exception:
                continue
    return removed


async def _cleanup_loop():
    while True:
        await asyncio.sleep(600)  # Run every 10 minutes
        cleanup_expired_uploads()


@asynccontextmanager
async def lifespan(app: FastAPI):
    cleanup_expired_uploads()
    task = asyncio.create_task(_cleanup_loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="QDoc — Suite PDF + OCR", version="2.2.0", lifespan=lifespan)


def _safe_filename(name: str, suffix: str, ext: str) -> str:
    stem = Path(name or "documento").stem
    clean = re.sub(r"[^a-zA-Z0-9._ -]", "_", stem).strip(" ._") or "documento"
    return f"{clean[:80]}{suffix}.{ext}"


async def _read_limited(upload: UploadFile) -> bytes:
    data = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"El archivo supera el límite máximo permitido de {MAX_UPLOAD_MB} MB.",
        )
    if not data:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    return data


def _get_doc_path(doc_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{12}", doc_id or ""):
        raise HTTPException(status_code=400, detail="ID de documento inválido.")
    info = DOCS.get(doc_id)
    path = Path(info["path"]) if info else (UPLOAD_DIR / f"{doc_id}.pdf")
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="Documento no encontrado o expirado por privacidad (30 min). Súbelo de nuevo.",
        )
    return path


class ExportRequest(BaseModel):
    blocks_by_page: Dict[str, List[Dict[str, Any]]]
    signatures_by_page: Optional[Dict[str, List[Dict[str, Any]]]] = None
    make_searchable: bool = True
    filename: str = "documento_editado.pdf"


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def track_tool(tool_name: str) -> None:
    """Increment anonymous usage counter for a tool."""
    try:
        stats = _read_json(STATS_FILE, {"tools": {}, "total_actions": 0})
        stats.setdefault("tools", {})
        stats["tools"][tool_name] = int(stats["tools"].get(tool_name, 0)) + 1
        stats["total_actions"] = int(stats.get("total_actions", 0)) + 1
        stats["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_json(STATS_FILE, stats)
    except Exception:
        pass


def _detect_source(referer: str) -> str:
    r = (referer or "").lower()
    if not r:
        return "Directo"
    if "tiktok" in r:
        return "TikTok"
    if "youtube" in r or "youtu.be" in r:
        return "YouTube"
    if "facebook" in r or "fb." in r:
        return "Facebook"
    if "instagram" in r:
        return "Instagram"
    if "google" in r:
        return "Google"
    if "whatsapp" in r:
        return "WhatsApp"
    return "Otro"


def track_visit(request: Request) -> None:
    """Record an anonymous page visit (device, traffic source, unique visitor hash)."""
    try:
        ua = request.headers.get("user-agent", "")
        # Ignore automated healthcheck bots
        if any(b in ua.lower() for b in ("healthcheck", "uptime", "railway", "bot", "crawler", "spider")):
            return
        ip = (
            request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else "unknown")
        )
        visitor_hash = hashlib.sha256(f"{ip}|{ua}".encode("utf-8")).hexdigest()[:12]
        device = "Celular" if any(m in ua.lower() for m in ("mobile", "android", "iphone", "ipad")) else "PC"
        source = _detect_source(request.headers.get("referer", ""))

        stats = _read_json(
            STATS_FILE,
            {
                "tools": {},
                "total_actions": 0,
                "total_visits": 0,
                "unique_hashes": [],
                "sources": {},
                "devices": {},
                "recent_visits": [],
            },
        )
        stats["total_visits"] = int(stats.get("total_visits", 0)) + 1
        hashes = set(stats.get("unique_hashes", []))
        hashes.add(visitor_hash)
        stats["unique_hashes"] = list(hashes)[-5000:]
        stats["unique_visitors"] = len(hashes)

        sources = stats.setdefault("sources", {})
        sources[source] = int(sources.get(source, 0)) + 1
        devices = stats.setdefault("devices", {})
        devices[device] = int(devices.get(device, 0)) + 1

        recent = stats.setdefault("recent_visits", [])
        recent.insert(
            0,
            {
                "time": datetime.now(timezone.utc).isoformat(),
                "device": device,
                "source": source,
                "visitor": visitor_hash[:6],
            },
        )
        stats["recent_visits"] = recent[:50]
        stats["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_json(STATS_FILE, stats)
    except Exception:
        pass


class FeedbackRequest(BaseModel):
    category: str = "Nueva herramienta"
    rating: int = 5
    message: str
    contact: str = ""
    current_view: str = "home"


class OrganizeRequest(BaseModel):
    pages: List[Dict[str, int]]
    filename: str = "documento_organizado.pdf"


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "max_upload_mb": MAX_UPLOAD_MB,
        "ttl_minutes": UPLOAD_TTL_SECONDS // 60,
        "fonts_loaded": len(list_font_families()),
    }


@app.get("/api/fonts")
def get_fonts():
    return {"fonts": list_font_families()}


@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Por favor sube un archivo .pdf válido.")

    raw = await _read_limited(file)
    doc_id = uuid.uuid4().hex[:12]
    dest = UPLOAD_DIR / f"{doc_id}.pdf"
    dest.write_bytes(raw)

    try:
        info = get_pdf_info(dest)
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"No se pudo leer el PDF: {exc}")

    DOCS[doc_id] = {
        "doc_id": doc_id,
        "filename": file.filename,
        "path": str(dest),
    }

    return {
        "doc_id": doc_id,
        "filename": file.filename,
        **info,
    }


@app.get("/api/doc/{doc_id}/page/{page_num}/image")
def get_page_image(
    doc_id: str,
    page_num: int,
    dpi: int = Query(default=150, ge=40, le=300),
):
    pdf_path = _get_doc_path(doc_id)
    try:
        png_bytes = render_page_png(pdf_path, page_num, dpi=dpi)
    except IndexError:
        raise HTTPException(status_code=404, detail="Número de página inválido.")
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=1800"},
    )


@app.get("/api/doc/{doc_id}/page/{page_num}/native-text")
def get_native_text(doc_id: str, page_num: int):
    pdf_path = _get_doc_path(doc_id)
    try:
        blocks = extract_native_blocks(pdf_path, page_num)
    except IndexError:
        raise HTTPException(status_code=404, detail="Número de página inválido.")
    track_tool("ocr")
    return {"page": page_num, "blocks": blocks}


@app.post("/api/doc/{doc_id}/page/{page_num}/ocr")
def ocr_page(
    doc_id: str,
    page_num: int,
    dpi: int = Query(default=200, ge=100, le=300),
):
    pdf_path = _get_doc_path(doc_id)
    try:
        blocks = run_ocr_on_page(pdf_path, page_num, dpi=dpi)
    except IndexError:
        raise HTTPException(status_code=404, detail="Número de página inválido.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error al ejecutar OCR: {exc}")
    track_tool("ocr")
    return {"page": page_num, "blocks": blocks}


@app.post("/api/doc/{doc_id}/export")
def export_pdf(doc_id: str, payload: ExportRequest):
    pdf_path = _get_doc_path(doc_id)
    try:
        pdf_bytes = export_edited_pdf(
            pdf_path,
            payload.blocks_by_page,
            make_searchable=payload.make_searchable,
            signatures_by_page=payload.signatures_by_page,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error al generar el PDF: {exc}")

    track_tool("editor_export")
    safe_name = _safe_filename(payload.filename, "_editado", "pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


# --- Suite Tools Endpoints ---


@app.post("/api/tools/merge")
async def tool_merge(files: List[UploadFile] = File(...)):
    if len(files) < 2:
        raise HTTPException(status_code=400, detail="Sube al menos 2 archivos PDF para unir.")
    raw_list = [await _read_limited(f) for f in files]
    try:
        out_bytes = merge_pdfs(raw_list)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"No se pudieron unir los PDFs: {exc}")
    track_tool("merge")
    return Response(
        content=out_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="pdfs_unidos.pdf"'},
    )


@app.post("/api/tools/organize/{doc_id}")
def tool_organize(doc_id: str, payload: OrganizeRequest):
    pdf_path = _get_doc_path(doc_id)
    try:
        out_bytes = organize_pdf(pdf_path, payload.pages)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Error al organizar páginas: {exc}")
    track_tool("organize")
    safe_name = _safe_filename(payload.filename, "_organizado", "pdf")
    return Response(
        content=out_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.post("/api/tools/compress")
async def tool_compress(
    file: UploadFile = File(...),
    level: str = Form("medium"),
):
    raw = await _read_limited(file)
    try:
        out_bytes, orig_size, new_size = compress_pdf(raw, level=level)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Error al comprimir el PDF: {exc}")

    track_tool("compress")
    saved_pct = round(max(0.0, (1 - new_size / max(1, orig_size)) * 100), 1)
    safe_name = _safe_filename(file.filename or "documento", "_comprimido", "pdf")
    return Response(
        content=out_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "X-Original-Size": str(orig_size),
            "X-Compressed-Size": str(new_size),
            "X-Saved-Percent": str(saved_pct),
        },
    )


@app.post("/api/tools/images-to-pdf")
async def tool_images_to_pdf(files: List[UploadFile] = File(...)):
    if not files:
        raise HTTPException(status_code=400, detail="Sube al menos una imagen.")
    raw_list = [await _read_limited(f) for f in files]
    try:
        out_bytes = images_to_pdf(raw_list)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Error al convertir imágenes: {exc}")
    track_tool("images_to_pdf")
    return Response(
        content=out_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="imagenes_a_pdf.pdf"'},
    )


@app.post("/api/tools/pdf-to-images")
async def tool_pdf_to_images(
    file: UploadFile = File(...),
    fmt: str = Form("png"),
    dpi: int = Form(150),
):
    raw = await _read_limited(file)
    try:
        zip_bytes = pdf_to_images_zip(raw, fmt=fmt, dpi=max(72, min(300, dpi)))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Error al convertir PDF a imágenes: {exc}")
    track_tool("pdf_to_images")
    safe_name = _safe_filename(file.filename or "documento", "_imagenes", "zip")
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.post("/api/tools/pdf-to-word")
async def tool_pdf_to_word(
    file: UploadFile = File(...),
    use_ocr: bool = Form(True),
):
    raw = await _read_limited(file)
    try:
        docx_bytes = pdf_to_docx(raw, use_ocr=use_ocr)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Error al convertir PDF a Word: {exc}")
    track_tool("pdf_to_word")
    safe_name = _safe_filename(file.filename or "documento", "", "docx")
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.post("/api/tools/protect")
async def tool_protect(
    file: UploadFile = File(...),
    password: str = Form(...),
):
    raw = await _read_limited(file)
    try:
        out_bytes = protect_pdf(raw, password)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    track_tool("protect")
    safe_name = _safe_filename(file.filename or "documento", "_protegido", "pdf")
    return Response(
        content=out_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.post("/api/tools/unlock")
async def tool_unlock(
    file: UploadFile = File(...),
    password: str = Form(""),
):
    raw = await _read_limited(file)
    try:
        out_bytes = unlock_pdf(raw, password)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    track_tool("unlock")
    safe_name = _safe_filename(file.filename or "documento", "_desbloqueado", "pdf")
    return Response(
        content=out_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.post("/api/tools/pdf-to-audio")
async def tool_pdf_to_audio(
    file: UploadFile = File(...),
    voice: str = Form("es_mx_mujer"),
    rate: str = Form("+0%"),
    use_ocr: bool = Form(True),
):
    raw = await _read_limited(file)
    try:
        mp3_bytes, char_count = await pdf_to_audio_mp3(
            raw, voice_key=voice, rate=rate, use_ocr=use_ocr
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Error al generar audio: {exc}")
    track_tool("pdf_to_audio")
    safe_name = _safe_filename(file.filename or "documento", "_audio", "mp3")
    return Response(
        content=mp3_bytes,
        media_type="audio/mpeg",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "X-Char-Count": str(char_count),
        },
    )


@app.post("/api/tools/pdf-to-audio-reader")
async def tool_pdf_to_audio_reader(
    file: UploadFile = File(...),
    voice: str = Form("es_mx_mujer"),
    rate: str = Form("+0%"),
    use_ocr: bool = Form(True),
    start_page: int = Form(1),
    end_page: int = Form(10),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Por favor sube un archivo .pdf válido.")
    raw = await _read_limited(file)
    doc_id = uuid.uuid4().hex[:12]
    pdf_dest = UPLOAD_DIR / f"{doc_id}.pdf"
    mp3_dest = UPLOAD_DIR / f"{doc_id}.mp3"
    pdf_dest.write_bytes(raw)
    DOCS[doc_id] = {"doc_id": doc_id, "filename": file.filename, "path": str(pdf_dest)}

    try:
        mp3_bytes, total_pdf_pages, pages_info, segments = await pdf_to_audio_reader(
            pdf_dest,
            voice_key=voice,
            rate=rate,
            use_ocr=use_ocr,
            start_page=start_page,
            end_page=end_page,
        )
    except Exception as exc:
        pdf_dest.unlink(missing_ok=True)
        DOCS.pop(doc_id, None)
        raise HTTPException(status_code=400, detail=f"Error al generar lectura sincronizada: {exc}")

    mp3_dest.write_bytes(mp3_bytes)
    track_tool("pdf_to_audio")
    return {
        "doc_id": doc_id,
        "filename": file.filename,
        "total_pdf_pages": total_pdf_pages,
        "audio_url": f"/api/doc/{doc_id}/audio",
        "pages": pages_info,
        "segments": segments,
    }


@app.get("/api/doc/{doc_id}/audio")
def get_doc_audio(doc_id: str):
    if not re.fullmatch(r"[a-f0-9]{12}", doc_id or ""):
        raise HTTPException(status_code=400, detail="ID inválido.")
    mp3_path = UPLOAD_DIR / f"{doc_id}.mp3"
    if not mp3_path.exists():
        raise HTTPException(status_code=404, detail="Audio no encontrado o expirado.")
    return FileResponse(str(mp3_path), media_type="audio/mpeg", filename=f"qdoc_{doc_id}.mp3")


@app.post("/api/tools/summarize")
async def tool_summarize(
    file: UploadFile = File(...),
    num_points: int = Form(6),
    use_ocr: bool = Form(True),
):
    raw = await _read_limited(file)
    try:
        result = summarize_pdf(raw, num_points=num_points, use_ocr=use_ocr)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Error al resumir el PDF: {exc}")
    track_tool("summarize")
    return result


@app.post("/api/tools/translate")
async def tool_translate(
    file: UploadFile = File(...),
    target_lang: str = Form("es"),
    use_ocr: bool = Form(True),
):
    raw = await _read_limited(file)
    try:
        preview_text, docx_bytes = translate_pdf_to_docx(
            raw, target_lang=target_lang, use_ocr=use_ocr, max_pages=8
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Error al traducir el PDF: {exc}")

    doc_id = uuid.uuid4().hex[:12]
    docx_dest = UPLOAD_DIR / f"{doc_id}.docx"
    docx_dest.write_bytes(docx_bytes)
    track_tool("translate")
    return {
        "doc_id": doc_id,
        "translated_text": preview_text,
        "download_url": f"/api/doc/{doc_id}/docx",
        "filename": _safe_filename(file.filename or "documento", f"_{target_lang}", "docx"),
    }


@app.get("/api/doc/{doc_id}/docx")
def get_doc_docx(doc_id: str):
    if not re.fullmatch(r"[a-f0-9]{12}", doc_id or ""):
        raise HTTPException(status_code=400, detail="ID inválido.")
    p = UPLOAD_DIR / f"{doc_id}.docx"
    if not p.exists():
        raise HTTPException(status_code=404, detail="Archivo traducido expirado.")
    return FileResponse(
        str(p),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"qdoc_{doc_id}_traducido.docx",
    )


@app.post("/api/feedback")
def submit_feedback(payload: FeedbackRequest):
    msg = (payload.message or "").strip()
    if len(msg) < 3:
        raise HTTPException(status_code=400, detail="Por favor escribe un poco más de detalle.")
    items = _read_json(FEEDBACK_FILE, [])
    entry = {
        "id": uuid.uuid4().hex[:10],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "category": (payload.category or "Otro")[:40],
        "rating": max(1, min(5, int(payload.rating or 5))),
        "message": msg[:1200],
        "contact": (payload.contact or "").strip()[:120],
        "current_view": (payload.current_view or "home")[:30],
        "status": "pending",
    }
    items.insert(0, entry)
    _write_json(FEEDBACK_FILE, items[:500])
    return {"ok": True, "id": entry["id"]}


@app.get("/api/admin/dashboard")
def admin_dashboard(key: str = Query("")):
    if key != ADMIN_KEY:
        raise HTTPException(status_code=401, detail="Clave de administrador incorrecta.")
    stats = _read_json(STATS_FILE, {"tools": {}, "total_actions": 0})
    feedback = _read_json(FEEDBACK_FILE, [])
    return {"stats": stats, "feedback": feedback}


@app.post("/api/admin/feedback/{item_id}/toggle")
def admin_toggle_feedback(item_id: str, key: str = Query("")):
    if key != ADMIN_KEY:
        raise HTTPException(status_code=401, detail="Clave de administrador incorrecta.")
    items = _read_json(FEEDBACK_FILE, [])
    for it in items:
        if it.get("id") == item_id:
            it["status"] = "done" if it.get("status") != "done" else "pending"
            _write_json(FEEDBACK_FILE, items)
            return {"ok": True, "status": it["status"]}
    raise HTTPException(status_code=404, detail="Sugerencia no encontrada.")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/admin")
def admin_page():
    return FileResponse(str(STATIC_DIR / "admin.html"))


@app.get("/")
def index(request: Request):
    track_visit(request)
    return FileResponse(str(STATIC_DIR / "index.html"))
