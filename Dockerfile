FROM python:3.11-slim

ENV PYTHONPATH=/app/src
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app
COPY . /app
EXPOSE 24423

CMD ["python3", "-m", "coatdrift", "--db", "/app/data/coatdrift.db", "serve", "--host", "0.0.0.0", "--port", "24423"]

