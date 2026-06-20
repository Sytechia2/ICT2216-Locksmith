FROM python:3.12.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . .

RUN addgroup --system app && \
    adduser --system --ingroup app --home /app app && \
    mkdir -p /app/instance /app/instance/flask_session && \
    chown -R app:app /app

USER app

EXPOSE 5000

CMD ["sh", "-c", "flask db upgrade && python seed_products.py && python seed_service_jobs.py && python seed_staff.py && gunicorn --bind 0.0.0.0:5000 --workers 2 --access-logfile - --error-logfile - run:app"]

