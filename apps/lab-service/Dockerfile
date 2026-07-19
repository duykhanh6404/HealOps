FROM python:3.11-slim
WORKDIR /app
COPY apps/requirements-apps.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY shared/ /app/shared/
COPY apps/lab-service/app/ /app/apps/lab-service/app/
ENV PYTHONUNBUFFERED=1
EXPOSE 8082
CMD ["python", "apps/lab-service/app/main.py"]
