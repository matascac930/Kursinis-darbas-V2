FROM python:3.13-slim
RUN pip install --no-cache-dir paho-mqtt==2.1.0
COPY src/collector.py /app/collector.py
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "/app/collector.py"]
