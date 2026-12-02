# ЛР9: контейнеризований застосунок (Flask + gunicorn)
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
# 1 процес, 4 потоки: один екземпляр обробляє обмежену кількість запитів одночасно
CMD ["gunicorn", "-b", "0.0.0.0:8000", "-w", "1", "--threads", "4", "--access-logfile", "-", "app:app"]
