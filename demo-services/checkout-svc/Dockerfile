FROM python:3.11-slim
WORKDIR /app
COPY checkout-svc/requirements.txt ./checkout-svc/requirements.txt
RUN pip install --no-cache-dir -r checkout-svc/requirements.txt
COPY shared/ ./shared/
COPY checkout-svc/ ./checkout-svc/
EXPOSE 5003
CMD ["python", "checkout-svc/app.py"]