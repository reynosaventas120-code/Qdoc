# Cómo subir FolioStudio a internet (Gratis o bajo costo)

Tu proyecto ya está empaquetado con **Docker** (`Dockerfile`), fuentes abiertas instaladas para Linux, límite de 25 MB y borrado automático cada 30 minutos.

## Opción 1: Subirlo a Render.com (más sencillo)
1. Crea una cuenta gratuita en [GitHub](https://github.com) y sube la carpeta `pdf-ocr-editor` como un repositorio.
2. Crea una cuenta gratuita en [Render.com](https://render.com) conectada con tu GitHub.
3. Haz clic en **New + → Web Service** (o **Blueprint** para detectar `render.yaml` automáticamente).
4. Selecciona tu repositorio y pulsa **Deploy**.
5. En ~3–5 minutos te dará una URL pública lista para poner en tu bio de TikTok (por ejemplo `https://foliostudio.onrender.com`).

> Nota: El plan gratuito de Render tiene 512 MB de RAM y se duerme tras 15 min sin visitas. Cuando empieces a recibir tráfico real de TikTok, pasar a un plan de ~\$5–\$7 USD/mes (en Railway, Render Starter o un VPS con 2 GB de RAM) hará que el OCR sea mucho más rápido y sin pausas.

## Opción 2: Railway.app (muy rápido y detecta Dockerfile solo)
1. Entra a [Railway.app](https://railway.app) con GitHub.
2. **New Project → Deploy from GitHub Repo** → selecciona tu repositorio.
3. Railway construirá el `Dockerfile` automáticamente y te generará un dominio público desde **Settings → Networking → Generate Domain**.

## Verificación rápida
Una vez desplegado, abre `https://TU-URL/api/health` y deberías ver:
```json
{"status": "ok", "max_upload_mb": 25, "ttl_minutes": 30, "fonts_loaded": ...}
```
