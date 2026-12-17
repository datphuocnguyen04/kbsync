FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY scraper/ scraper/
COPY kb/ kb/
COPY main.py ask.py ./

RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app

# Runs one sync and exits (0 = success). Pass the key with: docker run -e API_KEY=... <image>
ENTRYPOINT ["python", "main.py"]
