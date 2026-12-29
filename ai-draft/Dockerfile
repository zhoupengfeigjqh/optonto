FROM python:3.11-slim-bookworm

COPY --from=docker:29-cli /usr/local/bin/docker /usr/local/bin/docker

WORKDIR /app

COPY ai-draft/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY ai-draft/contract.py ./contract.py
COPY ai-draft/app ./app

ENV PYTHONUNBUFFERED=1 \
    AI_DRAFT_WORKSPACE=/workspace

RUN mkdir -p /workspace

EXPOSE 8010

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
