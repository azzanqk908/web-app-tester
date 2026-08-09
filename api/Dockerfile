FROM mcr.microsoft.com/playwright/python:v1.62.0-jammy

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Run as the unprivileged user that ships with the Playwright image (uid 1000;
# the browsers under /ms-playwright are world-readable). The bind-mounted /data
# is created up front and handed to pwuser so the non-root process can write
# runs, reports and the SQLite db. On a host bind mount, ensure ./data is
# writable by uid 1000 (scripts/start.sh creates it as the host user).
RUN mkdir -p /data && chown -R pwuser:pwuser /app /data
USER pwuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
