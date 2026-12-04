# Use a slim Python 3.11 base image for the Flask service runtime.
FROM python:3.11-slim
# Set the working directory so the container mirrors the local sibling folder layout under /app.
WORKDIR /app
# Copy only requirements first so dependency installs can be cached before the application code changes.
COPY frontend-svc/requirements.txt ./frontend-svc/requirements.txt
# Install Python dependencies from the service-specific requirements file.
RUN pip install --no-cache-dir -r frontend-svc/requirements.txt
# Copy the shared sibling module so the relative import path remains valid in the container.
COPY shared/ ./shared/
# Copy the frontend service code into its own subdirectory to preserve the local project structure.
COPY frontend-svc/ ./frontend-svc/
# Expose the Flask port used by this service.
EXPOSE 5000
# Start the service from its mirrored path inside the container.
CMD ["python", "frontend-svc/app.py"]