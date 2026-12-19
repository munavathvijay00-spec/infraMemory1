FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/dashboard.py backend/local_memory.py backend/
COPY frontend/index.html frontend/
COPY InfraMindLab.py InfraMindStart.py ./
CMD ["python","-m","uvicorn","InfraMindStart:app","--host","0.0.0.0","--port","5190"]
COPY tests/smoke.py tests/
