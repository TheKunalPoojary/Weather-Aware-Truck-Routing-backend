# Django API for Weather-Aware Truck Routing.
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CACHE_DIR=/tmp/truck-routing-cache
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home app && mkdir -p "$CACHE_DIR" && chown app "$CACHE_DIR"
USER app

EXPOSE 8000
# Hosts like Render set $PORT; default to 8000 locally. Views are sync and wait on
# upstream APIs, so threaded WSGI workers fit. `exec` lets gunicorn receive stop signals.
CMD ["sh", "-c", "exec gunicorn config.wsgi:application -b 0.0.0.0:${PORT:-8000} -w ${WEB_CONCURRENCY:-2} --threads 4 --timeout 60 --access-logfile -"]
