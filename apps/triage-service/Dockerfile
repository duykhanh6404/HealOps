FROM python:3.11-slim
WORKDIR /app
COPY apps/requirements-apps.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY shared/ /app/shared/
COPY apps/triage-service/app/ /app/apps/triage-service/app/
ENV PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "apps/triage-service/app/main.py"]
