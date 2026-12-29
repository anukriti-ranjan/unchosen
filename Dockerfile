FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY unchosen/ unchosen/
COPY skills/ skills/
RUN python -m pip install --no-cache-dir . && mkdir /data && chown 10001:10001 /data
WORKDIR /data
USER 10001:10001
ENV UNCHOSEN_DATA=/data UNCHOSEN_API_PORT=8000 UNCHOSEN_WEB_PORT=3000
CMD ["unchosen"]
