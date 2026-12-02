"""
ЛР9. Контейнеризована версія застосунку з ЛР8 (API ресторанів + DynamoDB у LocalStack).
Кожен екземпляр повертає свій ідентифікатор INSTANCE_ID — так видно, хто обробив запит.

  GET    /                  — ідентифікатор екземпляра
  GET    /health            — перевірка працездатності (200 / 503)
  GET    /work?ms=20        — «важкий» запит: навантажує CPU на ~ms мілісекунд
  POST   /restaurants       — створити запис
  GET    /restaurants       — список
  GET    /restaurants/<id>  — один запис
  DELETE /restaurants/<id>  — видалити
"""
import os
import socket
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from flask import Flask, jsonify, request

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


@app.after_request
def add_instance_header(resp):
    resp.headers["X-Instance"] = INSTANCE
    return resp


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
