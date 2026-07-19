FROM python:3.11-slim
WORKDIR /app
COPY apps/requirements-apps.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY shared/ /app/shared/
COPY apps/pharmacy-service/app/ /app/apps/pharmacy-service/app/
ENV PYTHONUNBUFFERED=1
EXPOSE 8083
CMD ["python", "apps/pharmacy-service/app/main.py"]
