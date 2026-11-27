FROM apache/airflow:3.4.0-python3.12

COPY --chown=airflow:root requirements.txt /opt/fmcg-requirements.txt
RUN python -m venv /home/airflow/fmcg-venv \
    && /home/airflow/fmcg-venv/bin/pip install --no-cache-dir -r /opt/fmcg-requirements.txt
