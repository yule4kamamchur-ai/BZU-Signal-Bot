FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY zenalgo*.py index.html multi_scanner.js live_terminal.css ./
CMD ["python", "zenalgo_worker.py"]
