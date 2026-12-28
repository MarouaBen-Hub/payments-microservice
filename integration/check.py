"""Run only on a fresh compose.test.yaml stack with the fake Orders service."""
import json
import os
import time

import httpx
import pika
from kafka import KafkaConsumer, KafkaProducer, TopicPartition

assert os.environ["REQUIRE_JWT"] == "false"
base = "http://127.0.0.1:8085/api/payments"
order = "order-123"
body = {"orderId": order, "method": "CARD"}
response = httpx.post(base, json=body, timeout=15)
assert response.status_code == 201, response.text
payment = response.json()
assert payment["amount"] == 249.9 and payment["status"] == "SUCCESS"
assert httpx.post(base, json=body).status_code == 409
print("PostgreSQL and Orders OK", flush=True)
servers = os.environ["KAFKA_BOOTSTRAP_SERVERS"]
consumer = KafkaConsumer( bootstrap_servers=servers, auto_offset_reset="earliest",
                         consumer_timeout_ms=45000, enable_auto_commit=False)
consumer.assign([TopicPartition("payments", 0)])
consumer.seek_to_beginning()
success = next(json.loads(record.value) for record in consumer if record.key == order.encode())
assert success["type"] == "PaymentSucceeded" and success["paymentId"] == payment["id"]
consumer.close()
print("Kafka PaymentSucceeded OK", flush=True)
rabbit = pika.BlockingConnection(pika.URLParameters(os.environ["RABBITMQ_URL"]))
channel = rabbit.channel()
channel.queue_declare(queue="shipping_requests", durable=True)
for _ in range(30):
    envelope, properties, raw = channel.basic_get("shipping_requests")
    if envelope:
        shipment = json.loads(raw)
        assert shipment["type"] == "ShipmentRequested" and shipment["orderId"] == order
        assert properties.message_id == shipment["messageId"] and properties.delivery_mode == 2
        channel.basic_ack(envelope.delivery_tag)
        break
    time.sleep(1)
else:
    raise AssertionError("ShipmentRequested missing")
rabbit.close()
print("RabbitMQ ShipmentRequested OK", flush=True)
producer = KafkaProducer(bootstrap_servers=servers)
for _ in range(2):
    producer.send("orders", key=order.encode(), value=json.dumps(
        {"type": "OrderCancelled", "orderId": order, "eventId": "cancel-123"}).encode()).get(timeout=15)
producer.close()
for _ in range(45):
    if httpx.get(base + "/order/" + order).json()["status"] == "REFUNDED":
        break
    time.sleep(1)
else:
    raise AssertionError("Cancellation not consumed")
print("Kafka cancellation and refund OK")
declined = {"orderId": "order-declined", "method": "CARD"}
assert httpx.post(base, json=declined, timeout=15).status_code == 409
assert httpx.get(base + "/order/order-declined").json()["status"] == "FAILED"
assert httpx.get("http://order:8084/api/orders/order-declined").json()["status"] == "CANCELLED"
print("Definitive decline and Orders compensation OK")
