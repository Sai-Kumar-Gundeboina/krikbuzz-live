FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 DATABASE_PATH=/app/data/krikbuzz.sqlite3
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY __init__.py ./backend/__init__.py
COPY app ./backend/app
RUN useradd --create-home krikbuzz && mkdir -p /app/data && chown -R krikbuzz:krikbuzz /app/data
USER krikbuzz
EXPOSE 8000
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
