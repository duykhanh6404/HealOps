FROM python:3.11-slim
WORKDIR /app
COPY apps/requirements-apps.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY shared/ /app/shared/
COPY apps/appointment-service/app/ /app/apps/appointment-service/app/
ENV PYTHONUNBUFFERED=1
EXPOSE 8081
CMD ["python", "apps/appointment-service/app/main.py"]
