FROM python:3.11-slim-bookworm

COPY --from=docker:29-cli /usr/local/bin/docker /usr/local/bin/docker

WORKDIR /app

COPY ai-draft/oops/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY ai-draft/contract.py ./contract.py
COPY ai-draft/oops ./oops

ENV PYTHONUNBUFFERED=1

EXPOSE 8011

CMD ["uvicorn", "oops.server:app", "--host", "0.0.0.0", "--port", "8011"]
