# FAULTLINE with its page, and the connector of the company that it watches. `docker compose up --build` uses it.

# 1. Build the web page.
FROM node:24-slim AS page
WORKDIR /web
COPY web/package.json web/package-lock.json ./
# npm says nothing when the download of an optional part fails, such as the compiler for Linux. So look, and try once more.
RUN npm ci --no-audit --no-fund && (npx --no-install tsc --version || (npm ci --no-audit --no-fund && npx --no-install tsc --version))
COPY web/ ./
RUN npm run build

# 2. FAULTLINE: installed as a package, like at any company.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home app
COPY pyproject.toml LICENSE LICENSES.md /framework/
COPY faultline/ /framework/faultline/
RUN pip install --no-cache-dir --no-deps /framework && rm -r /framework
# The connector belongs to the company. `company` is its repository, see docker-compose.yml. Only this one file is taken.
COPY --from=company monitoring/tadam_connector.py ./
COPY incident_files/ incident_files/
COPY --from=page /web/dist web/dist
RUN mkdir runs && chown app runs
USER app
EXPOSE 8000
ENV FAULTLINE_PAGE=web/dist
CMD ["faultline", "start", "--host", "0.0.0.0"]
