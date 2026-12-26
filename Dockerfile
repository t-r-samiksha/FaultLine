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
# connectors.env chooses requirements-connectors.txt, with the libraries for the other systems.
ARG REQUIREMENTS=requirements.txt
COPY requirements.txt requirements-connectors.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r $REQUIREMENTS && useradd --create-home app && mkdir /code && chown app /code \
    && if [ "$REQUIREMENTS" != requirements.txt ]; then apt-get update -q && apt-get install -qy --no-install-recommends git && rm -rf /var/lib/apt/lists/*; fi

# 2. The platform we break. Its image holds the fault injector, and FAULTLINE's does not.
FROM python AS platform
COPY manage.py ./
COPY mini_fedex/ mini_fedex/
COPY injector/ injector/
COPY mini_fedex_site/ mini_fedex_site/
RUN mkdir -p injector/answers && chown -R app injector/answers
USER app
ENTRYPOINT ["python", "manage.py"]

# 3. FAULTLINE: installed as a package, like at any company. The demo's connector is beside it and is loaded by a setting.
FROM python AS faultline
COPY pyproject.toml LICENSE LICENSES.md /framework/
COPY faultline/ /framework/faultline/
RUN pip install --no-cache-dir --no-deps /framework && rm -r /framework
COPY demo_connectors/ demo_connectors/
COPY incident_files/ incident_files/
COPY --from=page /web/dist web/dist
RUN mkdir runs && chown app runs
USER app
EXPOSE 8000
ENV FAULTLINE_CONNECTOR=demo_connectors.mini_fedex:MiniFedexConnector FAULTLINE_PAGE=web/dist
CMD ["faultline", "start", "--host", "0.0.0.0"]
