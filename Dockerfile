FROM node:22-bookworm-slim AS node
FROM python:3.12-slim
WORKDIR /app
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY standalone.py tower.py lobby.py coop.py trade.py pets.py arena.py standalone-schema.sql transfer_archive.py ./
COPY scripts/import-save.py scripts/native-ledger.mjs scripts/native-host.mjs scripts/native-tower.mjs ./scripts/
# The contract suites run inside the image, so the shared fixture module
# has to be here as well.
COPY scripts/test-native-pipe.py ./scripts/
COPY native-engine.mjs ./
COPY client/ ./client/
ENV COFFEE_HOST=0.0.0.0 COFFEE_PORT=8786 PYTHONUNBUFFERED=1
CMD ["python","standalone.py"]
