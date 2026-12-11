FROM python:3.12-slim

WORKDIR /app

# Copy backend requirements and install dependencies
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# Copy backend source and knowledge documents
COPY backend /app/backend
COPY knowledge /app/knowledge

WORKDIR /app/backend

ENV HOST=0.0.0.0
ENV PORT=8000
ENV EMBEDDING_PROVIDER=chroma_default

EXPOSE 8000

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
