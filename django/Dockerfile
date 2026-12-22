# Django + PostgreSQL. Derleme bağlamı depo köküdür: ortak kurallar ../flask/modulus içindedir.
#   docker compose -f django/compose.yaml up -d --build
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DJANGO_STATIC_ROOT=/opt/modulus/static DJANGO_MEDIA_ROOT=/data/dosyalar
WORKDIR /opt/modulus/django
COPY django/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY flask/modulus /opt/modulus/flask/modulus
COPY flask/static /opt/modulus/flask/static
COPY django /opt/modulus/django
RUN DJANGO_SECRET_KEY=derleme python manage.py collectstatic --noinput \
    && useradd -r -m modulus && mkdir -p /data/dosyalar && chown -R modulus /data /opt/modulus/static
USER modulus
EXPOSE 8000
VOLUME ["/data"]
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/giris/', timeout=3).close()"
# collectstatic her açılışta: kaynak klasörü bağlıyken CSS/JS değişikliği yeniden başlatmayla gelir.
CMD ["sh", "-c", "python manage.py collectstatic --noinput -v0 && python manage.py migrate --noinput && python manage.py ensure_admin && exec gunicorn config.wsgi --bind 0.0.0.0:8000 --workers ${GUNICORN_WORKERS:-4} --timeout 60 --access-logfile -"]
