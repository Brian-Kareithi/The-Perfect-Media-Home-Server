FROM denoland/deno:bin AS deno
FROM python:3.12-slim
COPY --from=deno /deno /usr/local/bin/deno
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir spotdl fastapi "uvicorn[standard]" && pip install --no-cache-dir -U yt-dlp
WORKDIR /app
ENV HOME=/data/home PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8795/api/health')"
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8795"]
