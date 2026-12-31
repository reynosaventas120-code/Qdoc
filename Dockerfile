FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MAX_UPLOAD_MB=25 \
    UPLOAD_TTL_MINUTES=30

# Install system dependencies for OpenCV/PyMuPDF + rich open-source fonts (Serif, Sans, Mono, Garamond)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    fontconfig \
    fonts-liberation \
    fonts-dejavu-core \
    fonts-ebgaramond \
    fonts-noto-core \
    && fc-cache -f -v \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p uploads data && chmod -R 777 uploads data

EXPOSE 7860

CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-7860}"]
