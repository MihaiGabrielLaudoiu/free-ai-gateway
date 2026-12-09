FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* && useradd -r -u 10001 gw
COPY server.py /app/server.py
USER gw
EXPOSE 8080
CMD ["python3", "-I", "/app/server.py"]
