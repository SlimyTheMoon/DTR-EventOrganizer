# One image for both the bot and the web UI; compose picks the command.
FROM docker.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app

RUN useradd --uid 10001 --no-create-home dtr && mkdir -p /data/media && chown -R dtr /data
USER dtr

CMD ["uvicorn", "app.web.main:app", "--host", "0.0.0.0", "--port", "8000"]
