FROM python:3.11-slim
WORKDIR /app
COPY apps/requirements-apps.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY shared/ /app/shared/
COPY apps/billing-service/app/ /app/apps/billing-service/app/
ENV PYTHONUNBUFFERED=1
EXPOSE 8084
CMD ["python", "apps/billing-service/app/main.py"]
