# FolioStudio — Suite PDF + OCR

Suite web moderna para editar PDFs escaneados con **OCR local gratuito**, firmar documentos, unir, dividir/rotar, comprimir, convertir imágenes ↔ PDF y exportar PDF a Word (`.docx`).

## Funciones
- **Editar PDF + OCR:** reconocimiento óptico local (RapidOCR), detección automática de fuentes y estilos (negrita/cursiva), borrador de zonas/logos y capa de texto seleccionable.
- **Firmar PDF:** panel de dibujo a mano con colores de tinta y ubicación libre sobre la página.
- **Unir PDF:** combina múltiples documentos en el orden elegido.
- **Dividir y Organizar:** vista en cuadrícula para reordenar, rotar 90° o eliminar hojas.
- **Comprimir PDF:** 3 niveles de compresión con cálculo de porcentaje ahorrado.
- **Imágenes ↔ PDF:** convierte JPG/PNG/WebP a PDF o extrae páginas como `.ZIP`.
- **PDF a Word (`.docx`):** compatible con PDFs digitales y escaneados (con OCR automático).

## Ejecutar localmente
```bash
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\uvicorn app:app --host 127.0.0.1 --port 8765
```

Consulta [DESPLIEGUE.md](DESPLIEGUE.md) para subirlo a la nube con Docker.
