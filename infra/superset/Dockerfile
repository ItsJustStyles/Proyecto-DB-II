FROM apache/superset:6.1.0

USER root
RUN uv pip install --python /app/.venv/bin/python \
    "authlib==1.6.5" \
    "psycopg2-binary==2.9.10" \
    "pyhive==0.7.0" \
    "thrift==0.16.0" \
    "thrift-sasl==0.4.3"

WORKDIR /app
COPY superset_config.py /app/pythonpath/superset_config.py
COPY bootstrap.py /app/medicitas/bootstrap.py
COPY assets/ /app/medicitas/assets/

USER superset
