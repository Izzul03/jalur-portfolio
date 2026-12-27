FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
COPY requirements-phase2.txt .
RUN pip install --no-cache-dir -r requirements-phase2.txt
COPY . .
RUN useradd --uid 10001 --create-home jalur
USER jalur
CMD ["sh","-c","uvicorn public_app:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1 --no-proxy-headers --no-access-log --no-server-header --limit-concurrency 8"]
