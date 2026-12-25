# Three small images from one file. `docker compose up --build` uses them.

# 1. Build the web page.
FROM node:24-slim AS page
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS python
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home app

# 2. The platform we break. Its image holds the fault injector, and FAULTLINE's does not.
FROM python AS platform
COPY manage.py ./
COPY mini_fedex/ mini_fedex/
COPY injector/ injector/
COPY mini_fedex_site/ mini_fedex_site/
RUN mkdir -p injector/answers && chown -R app injector/answers
USER app
ENTRYPOINT ["python", "manage.py"]

# 3. FAULTLINE: the API, the watcher and the page.
FROM python AS faultline
COPY faultline/ faultline/
COPY incident_files/ incident_files/
COPY --from=page /web/dist web/dist
RUN mkdir runs && chown app runs
USER app
EXPOSE 8000
CMD ["python", "-m", "faultline.api", "--host", "0.0.0.0"]
