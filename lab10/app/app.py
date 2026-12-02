"""
ЛР10. Застосунок з ЛР9 + метрики Amazon CloudWatch (LocalStack).
ЛР9. Контейнеризована версія застосунку з ЛР8 (API ресторанів + DynamoDB у LocalStack).
Кожен екземпляр повертає свій ідентифікатор INSTANCE_ID — так видно, хто обробив запит.

  GET    /                  — ідентифікатор екземпляра
  GET    /health            — перевірка працездатності (200 / 503)
  GET    /work?ms=20        — «важкий» запит: навантажує CPU на ~ms мілісекунд
  POST   /restaurants       — створити запис
  GET    /restaurants       — список
  GET    /restaurants/<id>  — один запис
  DELETE /restaurants/<id>  — видалити
  POST   /chaos?fail=0.3&delay=200 — імітація збоїв: частка 500-х і додаткова затримка (мс)

Метрики (namespace Pipay/Catalog, публікуються через PutMetricData кожні 10 с):
  RequestCount (Count), ErrorCount (Count), Latency (Milliseconds, статистичний набір)
  з вимірами [Service=catalog] і [Service=catalog, Instance=appN]
"""
import os
import random
import socket
import threading
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from flask import Flask, g, jsonify, request

INSTANCE = os.environ.get("INSTANCE_ID", socket.gethostname())
TABLE_NAME = os.environ.get("TABLE_NAME", "Restaurants")
ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
STARTED = datetime.now(timezone.utc).isoformat()

app = Flask(__name__)
dynamodb = boto3.resource("dynamodb", endpoint_url=ENDPOINT, region_name="us-east-1",
                          aws_access_key_id="test", aws_secret_access_key="test")
table = dynamodb.Table(TABLE_NAME)


def ensure_table():
    """Створює таблицю, якщо її ще немає (перший екземпляр створює, інші — використовують)."""
    try:
        dynamodb.meta.client.describe_table(TableName=TABLE_NAME)
    except dynamodb.meta.client.exceptions.ResourceNotFoundException:
        try:
            dynamodb.create_table(TableName=TABLE_NAME, BillingMode="PAY_PER_REQUEST",
                                  KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                                  AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}])
        except dynamodb.meta.client.exceptions.ResourceInUseException:
            pass


def plain(item):
    return {k: (float(v) if isinstance(v, Decimal) else v) for k, v in item.items()}


# ---------------- CloudWatch-метрики ----------------
cloudwatch = boto3.client("cloudwatch", endpoint_url=ENDPOINT, region_name="us-east-1",
                          aws_access_key_id="test", aws_secret_access_key="test")
NAMESPACE = "Pipay/Catalog"
PUBLISH_EVERY = int(os.environ.get("METRICS_INTERVAL", "10"))
SKIP = ("/health", "/chaos")          # службові запити не рахуємо

_lock = threading.Lock()
_buf = {"count": 0, "errors": 0, "lat": []}
chaos = {"fail": float(os.environ.get("FAIL_RATE", "0")), "delay": int(os.environ.get("DELAY_MS", "0"))}


def _record(status, ms):
    with _lock:
        _buf["count"] += 1
        if status >= 500:
            _buf["errors"] += 1
        _buf["lat"].append(ms)


def _publish():
    """Раз на PUBLISH_EVERY с відправляє накопичені значення в CloudWatch (PutMetricData)."""
    while True:
        time.sleep(PUBLISH_EVERY)
        with _lock:
            count, errors, lat = _buf["count"], _buf["errors"], _buf["lat"]
            _buf.update(count=0, errors=0, lat=[])
        now = datetime.now(timezone.utc)
        data = []
        for dims in ([{"Name": "Service", "Value": "catalog"}],
                     [{"Name": "Service", "Value": "catalog"}, {"Name": "Instance", "Value": INSTANCE}]):
            data += [
                {"MetricName": "RequestCount", "Dimensions": dims, "Timestamp": now, "Value": count, "Unit": "Count"},
                {"MetricName": "ErrorCount", "Dimensions": dims, "Timestamp": now, "Value": errors, "Unit": "Count"},
            ]
            if lat:
                data.append({"MetricName": "Latency", "Dimensions": dims, "Timestamp": now, "Unit": "Milliseconds",
                             "StatisticValues": {"SampleCount": len(lat), "Sum": sum(lat),
                                                 "Minimum": min(lat), "Maximum": max(lat)}})
        try:
            cloudwatch.put_metric_data(Namespace=NAMESPACE, MetricData=data)
            if count:
                print(f"[metrics] {INSTANCE}: requests={count} errors={errors} "
                      f"avg_ms={sum(lat)/len(lat):.1f}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[metrics] publish failed: {e}", flush=True)


threading.Thread(target=_publish, daemon=True).start()


@app.before_request
def before():
    g.t0 = time.perf_counter()
    if request.path.startswith(SKIP):
        return None
    if chaos["delay"]:
        time.sleep(chaos["delay"] / 1000)
    if chaos["fail"] and random.random() < chaos["fail"]:
        return jsonify(error="injected failure", instance=INSTANCE), 500
    return None


@app.after_request
def add_instance_header(resp):
    resp.headers["X-Instance"] = INSTANCE
    if not request.path.startswith(SKIP):
        _record(resp.status_code, (time.perf_counter() - g.t0) * 1000)
    return resp


@app.post("/chaos")
def set_chaos():
    chaos["fail"] = float(request.args.get("fail", chaos["fail"]))
    chaos["delay"] = int(request.args.get("delay", chaos["delay"]))
    print(f"[chaos] {INSTANCE}: {chaos}", flush=True)
    return jsonify(instance=INSTANCE, **chaos)


@app.get("/")
def index():
    return jsonify(instance=INSTANCE, hostname=socket.gethostname(), started=STARTED)


@app.get("/health")
def health():
    try:
        dynamodb.meta.client.describe_table(TableName=TABLE_NAME)
        return jsonify(status="ok", instance=INSTANCE, dynamodb="ok")
    except Exception as e:  # noqa: BLE001
        return jsonify(status="fail", instance=INSTANCE, dynamodb=str(e)[:120]), 503


@app.get("/work")
def work():
    ms = min(int(request.args.get("ms", 20)), 500)
    end = time.perf_counter() + ms / 1000
    x = 0
    while time.perf_counter() < end:
        x += 1
    return jsonify(instance=INSTANCE, worked_ms=ms)


@app.post("/restaurants")
def create():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify(error="field 'name' is required"), 400
    item = {"id": str(uuid.uuid4()), "name": name, "cuisine": data.get("cuisine", "unknown"),
            "rating": Decimal(str(data.get("rating", 0))), "createdBy": INSTANCE,
            "createdAt": datetime.now(timezone.utc).isoformat()}
    table.put_item(Item=item)
    return jsonify(plain(item)), 201


@app.get("/restaurants")
def list_all():
    items = [plain(i) for i in table.scan().get("Items", [])]
    return jsonify(instance=INSTANCE, count=len(items), items=items)


@app.get("/restaurants/<item_id>")
def get_one(item_id):
    item = table.get_item(Key={"id": item_id}).get("Item")
    if not item:
        return jsonify(error=f"restaurant {item_id} not found"), 404
    return jsonify(instance=INSTANCE, item=plain(item))


@app.delete("/restaurants/<item_id>")
def delete_one(item_id):
    res = table.delete_item(Key={"id": item_id}, ReturnValues="ALL_OLD")
    if "Attributes" not in res:
        return jsonify(error=f"restaurant {item_id} not found"), 404
    return jsonify(instance=INSTANCE, deleted=item_id)


for attempt in range(30):          # LocalStack може стартувати повільніше за застосунок
    try:
        ensure_table()
        break
    except Exception:  # noqa: BLE001
        time.sleep(2)
