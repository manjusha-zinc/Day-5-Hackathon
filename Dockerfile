FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY data ./data
COPY static ./static
ENV PYTHONPATH=/app/src PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uvicorn hcrag.api:app --host 0.0.0.0 --port ${PORT} --workers ${WEB_CONCURRENCY:-2}"]
