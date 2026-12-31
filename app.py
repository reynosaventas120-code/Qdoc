import asyncio
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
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
    pdf_to_docx,
    pdf_to_images_zip,
    protect_pdf,
    unlock_pdf,
)

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
STATIC_DIR = BASE_DIR / "static"
UPLOAD_DIR.mkdir(exist_ok=True)

MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "25"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
UPLOAD_TTL_SECONDS = int(os.environ.get("UPLOAD_TTL_MINUTES", "30")) * 60

DOCS: Dict[str, Dict[str, Any]] = {}


def cleanup_expired_uploads() -> int:
    """Delete temporary uploaded PDFs older than UPLOAD_TTL_SECONDS for user privacy."""
    now = time.time()
    removed = 0
    for fp in UPLOAD_DIR.glob("*.pdf"):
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


app = FastAPI(title="FolioStudio — Suite PDF + OCR", version="2.1.0", lifespan=lifespan)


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
    safe_name = _safe_filename(file.filename or "documento", "_desbloqueado", "pdf")
    return Response(
        content=out_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))
