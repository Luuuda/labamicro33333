# ЛР10: інструменти аналізу — запити до CloudWatch, Alarm-и, графіки
FROM python:3.12-slim
RUN pip install --no-cache-dir boto3==1.35.36 matplotlib==3.9.2
WORKDIR /tools
COPY cw.py .
ENTRYPOINT ["python", "cw.py"]
