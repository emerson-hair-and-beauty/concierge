# Render builds the concierge-api service from this file (Docker runtime).
# It was deleted on 3 December 2026 in the belief that Render builds with pip,
# and the deploy of 8 December failed. Keep it.
FROM python:3.13-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --timeout 1000 -r requirements.txt

COPY app/ ./app
# The blog posts that the evidence reader opens (app/chat/knowledge/blog.py).
COPY data/simasia/emerson_blog_corpus.txt ./data/simasia/emerson_blog_corpus.txt

EXPOSE 8000

# Render gives the port in $PORT. Without it, the app uses 8000, as before.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
