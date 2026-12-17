# İsteğe bağlı: konteyner ile çalıştırma. docker build -t modulus -f deploy/Dockerfile .
FROM python:3.12-slim
WORKDIR /opt/modulus
COPY . /opt/modulus
RUN useradd -r modulus && mkdir -p /data && chown modulus /data
USER modulus
ENV MODULUS_HTTPS=1 MODULUS_PROXY=1 HOST=0.0.0.0
EXPOSE 8071
VOLUME ["/data"]
CMD ["python", "app.py", "--data", "/data", "--port", "8071"]
