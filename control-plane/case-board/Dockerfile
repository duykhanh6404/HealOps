FROM python:3.11-slim
WORKDIR /app
COPY control-plane/case-board/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY control-plane/case-board/app/ /app/app/
COPY config/ /app/config/
ENV PYTHONUNBUFFERED=1
EXPOSE 8102
CMD ["python", "-m", "app.main"]
