FROM python:3.11-slim
WORKDIR /app
COPY cart-svc/requirements.txt ./cart-svc/requirements.txt
RUN pip install --no-cache-dir -r cart-svc/requirements.txt
COPY shared/ ./shared/
COPY cart-svc/ ./cart-svc/
EXPOSE 5001
CMD ["python", "cart-svc/app.py"]
