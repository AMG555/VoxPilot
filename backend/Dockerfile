FROM node:22-alpine AS frontend-build
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libsndfile1 \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY backend/pyproject.toml backend/requirements.txt ./
COPY backend/app ./app
RUN pip install --no-cache-dir -r requirements.txt && pip install --no-cache-dir -e ".[speech]"

COPY --from=frontend-build /frontend/dist ./frontend/dist

ENV VOXPILOT_HOST=0.0.0.0
ENV VOXPILOT_PORT=8000
ENV VOXPILOT_DATA_DIR=/data

VOLUME ["/data"]
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
