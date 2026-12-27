import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from main import create_app
from storage import transaction
from test_payment import OrdersDouble


class ContractTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "payments.db"
        self.orders = OrdersDouble()
        self.orders.order["userId"] = "customer"
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        env = patch.dict(os.environ, JWT_ISSUER="https://issuer.test",
                         JWKS_URL="https://issuer.test/keys", JWT_AUDIENCE="payments")
        with env:
            app = create_app(self.path, orders_transport=httpx.MockTransport(self.orders.handle))
        keys = patch("jwt.PyJWKClient.get_signing_key_from_jwt")
        keys.start().return_value.key = self.key.public_key()
        self.addCleanup(keys.stop)
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def headers(self, scope="payments.read", **claims):
        payload = dict(sub="accountant", iss="https://issuer.test", aud="payments",
                       exp=int(time.time()) + 300, scope=scope)
        token = jwt.encode({**payload, **claims}, self.key, algorithm="RS256")
        return {"Authorization": "Bearer " + token}

    def test_reject_invalid_tokens(self):
        for headers in [{}, self.headers(exp=1), self.headers(aud="orders"),
                        self.headers(iss="unknown"), self.headers(nbf=int(time.time()) + 100)]:
            self.assertEqual(self.client.get("/api/payments", headers=headers).status_code, 401)
        self.assertEqual(self.client.get("/api/payments", headers=self.headers()).status_code, 200)

    def test_permissions_and_outbox(self):
        url = "/api/payments"
        body = {"orderId": "order-123", "method": "CARD"}
        self.assertEqual(self.client.post(url, json=body, headers=self.headers()).status_code, 403)
        self.assertEqual(self.client.post(url, json=body, headers=self.headers("payments.write")).status_code, 403)
        response = self.client.post(url, json=body, headers=self.headers("payments.write", sub="customer"))
        self.assertEqual(response.status_code, 201, response.text)
        refund = url + "/order/order-123/refund"
        self.assertEqual(self.client.post(refund, headers=self.headers()).status_code, 403)
        self.assertEqual(self.client.get(url, headers=self.headers()).json()[0]["status"], "SUCCESS")
        for _ in range(2):
            res = self.client.post(refund, headers=self.headers("payments.refund"))
            self.assertEqual(res.json()["status"], "REFUNDED")
        with transaction(self.path) as db:
            events = [json.loads(r["payload"]) for r in db.execute("SELECT payload FROM kafka_outbox ORDER BY id")]
            self.assertEqual([e["type"] for e in events], ["PaymentSucceeded", "PaymentRefunded"])
            self.assertEqual(events[0]["amount"], 249.9)
            shipments = list(db.execute("SELECT payload FROM rabbit_outbox"))
            self.assertEqual(len(shipments), 1)
            self.assertEqual(json.loads(shipments[0]["payload"])["type"], "ShipmentRequested")
