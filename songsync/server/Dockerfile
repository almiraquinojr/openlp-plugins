FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SONGSYNC_DB=/data/songsync.sqlite

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 1000 songsync \
    && mkdir /data && chown songsync:songsync /data
COPY app.py lyricsdiff.py ./

USER songsync
VOLUME ["/data"]
EXPOSE 8080
CMD ["waitress-serve", "--host=0.0.0.0", "--port=8080", "app:app"]
