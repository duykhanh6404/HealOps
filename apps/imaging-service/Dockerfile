FROM python:3.11-slim
WORKDIR /app
COPY apps/requirements-apps.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY shared/ /app/shared/
COPY apps/imaging-service/app/ /app/apps/imaging-service/app/
ENV PYTHONUNBUFFERED=1
EXPOSE 8085
CMD ["python", "apps/imaging-service/app/main.py"]
