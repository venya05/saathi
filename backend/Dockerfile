FROM python:3.11-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1
# Build from the repo root:  docker build -f backend/Dockerfile .   (testlab/ and sop_manager/ sit beside app/)
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY backend/scripts ./scripts
COPY data/seed.json ./data/seed.json
COPY testlab ./testlab
COPY sop_manager ./sop_manager
COPY insights_agent ./insights_agent
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --ws-ping-interval 20
