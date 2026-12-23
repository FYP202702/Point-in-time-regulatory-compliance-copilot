# Build context is the REPO ROOT (see docker-compose.yml) so the API can import copilot_data / copilot_shared.
FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt /tmp/root-requirements.txt
COPY backend/requirements.txt /tmp/api-requirements.txt
RUN pip install --no-cache-dir -r /tmp/root-requirements.txt -r /tmp/api-requirements.txt
COPY copilot_shared ./copilot_shared
COPY copilot_data ./copilot_data
COPY copilot_ai ./copilot_ai
COPY backend ./backend
EXPOSE 8000
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]