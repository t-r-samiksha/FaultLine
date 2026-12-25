# dbt does not support the newest Python, so it has its own small image.
FROM python:3.12-slim
RUN pip install --no-cache-dir "dbt-core==1.10.*" "dbt-postgres==1.9.*"
WORKDIR /project
ENTRYPOINT ["dbt"]
