"""Payments — contrat API v9 du groupe, port 8085."""

import asyncio
import json
import os
import sqlite3
import threading
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

import httpx
from messaging import ensure_outbox_tables, outbox_relay_loop, order_cancelled_consumer
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

SELECT = "SELECT id, order_id AS orderId, amount, method, status, created_at AS createdAt FROM payments"


class PaymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    orderId: str = Field(min_length=1, max_length=100)
    method: Literal["CARD", "CASH"]


class Payment(BaseModel):
    id: str
    orderId: str
    amount: float
    method: Literal["CARD", "CASH"]
    status: Literal["SUCCESS", "FAILED", "PENDING", "REFUNDED"]
    createdAt: str


def create_app(db_path=None, orders_url=None, orders_transport=None, auth_url=None,
               rabbitmq_url=None, kafka_bootstrap_servers=None, enable_refund_consumer=None):
    database = Path(db_path or os.getenv("PAYMENT_DB", Path(__file__).parent / "data" / "payments.db"))
    orders_url = (orders_url or os.getenv("ORDERS_URL", "http://localhost:8084")).rstrip("/")
    auth_url = (auth_url or os.getenv("AUTH_URL", "")).rstrip("/")
    rabbitmq_url = rabbitmq_url or os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    kafka_bootstrap_servers = kafka_bootstrap_servers or os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    if enable_refund_consumer is None:
        enable_refund_consumer = os.getenv("KAFKA_CONSUME_ORDER_CANCELLED", "false").lower() in {"1", "true", "yes"}

    @contextmanager
    def connect():
        db = sqlite3.connect(database, timeout=20)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @asynccontextmanager
    async def lifespan(app):
        database.parent.mkdir(parents=True, exist_ok=True)
        with connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS payments (
                id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL UNIQUE,
                amount REAL NOT NULL CHECK(amount >= 0),
                method TEXT NOT NULL CHECK(method IN ('CARD', 'CASH')),
                status TEXT NOT NULL CHECK(status IN ('SUCCESS', 'FAILED', 'PENDING', 'REFUNDED')),
                created_at TEXT NOT NULL
            )""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(payments)")}
            expected = {"id", "order_id", "amount", "method", "status", "created_at"}
            if columns != expected:
                raise RuntimeError("Ancienne base incompatible. Conservez-la et utilisez PAYMENT_DB=data/payments-v9.db.")
            ensure_outbox_tables(db)
        with httpx.Client(timeout=5, transport=orders_transport, follow_redirects=False) as client:
            app.state.http = client
            stop_consumer = threading.Event()
            app.state.stop_consumer = stop_consumer
            app.state.outbox_task = asyncio.create_task(
                outbox_relay_loop(database, rabbitmq_url, kafka_bootstrap_servers)
            )
            app.state.refund_consumer_thread = None
            if enable_refund_consumer:
                worker = threading.Thread(target=order_cancelled_consumer,
                    args=(database, kafka_bootstrap_servers, stop_consumer),
                    name="payments-order-cancelled-consumer", daemon=True)
                worker.start()
                app.state.refund_consumer_thread = worker
            yield
            stop_consumer.set()
            worker = app.state.refund_consumer_thread
            if worker is not None:
                await asyncio.to_thread(worker.join, 5)
            app.state.outbox_task.cancel()
            await asyncio.gather(app.state.outbox_task, return_exceptions=True)

    app = FastAPI(title="MSOA Payments — Contrat v9", version="9.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[value.strip() for value in os.getenv(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",") if value.strip()],
        allow_methods=["GET", "POST"], allow_headers=["Content-Type", "Authorization"],
    )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, exc):
        return JSONResponse(status_code=exc.status_code,
                            content={"message": str(exc.detail), "status": exc.status_code}, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse(status_code=400, content={
            "message": "orderId is required and method must be CARD or CASH.", "status": 400})

    @app.exception_handler(sqlite3.OperationalError)
    async def storage_error(request, exc):
        return JSONResponse(status_code=503, content={"message": "Payment storage is unavailable.", "status": 503})

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        return JSONResponse(status_code=500, content={"message": "Internal server error.", "status": 500})

    def remote(method, url, authorization, service, **kwargs):
        headers = {"Authorization": authorization} if authorization else {}
        try:
            response = app.state.http.request(method, url, headers=headers, **kwargs)
        except httpx.RequestError:
            raise HTTPException(503, f"{service} service is unavailable.") from None
        if response.status_code in (401, 403):
            raise HTTPException(response.status_code, "Invalid token or access denied.")
        if response.status_code == 404 and method == "GET" and service == "Orders":
            raise HTTPException(404, "Order not found.")
        if not response.is_success:
            raise HTTPException(502, f"{service} service returned an unexpected error.")
        try:
            data = response.json()
        except ValueError:
            raise HTTPException(502, f"{service} service returned invalid JSON.") from None
        if not isinstance(data, dict):
            raise HTTPException(502, f"{service} service returned an invalid response.")
        return data

    def authenticate(request: Request):
        # Le contrat autorise une phase sans validation tant qu'Auth n'est pas en place.
        # Avec AUTH_URL configurée, le jeton est réellement validé par /api/auth/me.
        if not auth_url:
            return
        authorization = request.headers.get("authorization", "")
        parts = authorization.split()
        if len(parts) != 2 or parts[0].lower() != "bearer":
            raise HTTPException(401, "Invalid or missing token.")
        user = remote("GET", auth_url + "/api/auth/me", authorization, "Auth")
        if not isinstance(user.get("id"), str) or not user["id"]:
            raise HTTPException(502, "Auth service returned an invalid user.")

    def get_order(url, order_id, authorization):
        order = remote("GET", url, authorization, "Orders")
        if order.get("id") != order_id or not isinstance(order.get("status"), str):
            raise HTTPException(502, "Orders service returned an invalid order.")
        return order

    def total(order):
        try:
            amount = Decimal(str(order["total"]))
            if not amount.is_finite() or amount < 0 or amount > Decimal("999999999999.99"):
                raise ValueError
            return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        except (KeyError, InvalidOperation, ValueError, TypeError):
            raise HTTPException(502, "Orders service returned an invalid total.") from None

    def shipment_requested(order, order_id):
        customer = order.get("customer")
        if not isinstance(customer, dict) or any(
            not isinstance(customer.get(key), str) or not customer[key].strip()
            for key in ("name", "address", "city")
        ):
            raise HTTPException(502, "Orders service returned an invalid delivery address.")
        return {
            "messageId": str(uuid4()),
            "type": "ShipmentRequested",
            "orderId": order_id,
            "address": f"{customer['address'].strip()}, {customer['city'].strip()}",
            "customer": {key: customer[key].strip() for key in ("name", "address", "city")},
        }

    def payment_event(payment, event_type, reason=None):
        event = {
            "eventId": str(uuid4()),
            "type": event_type,
            "orderId": payment["orderId"],
            "occurredAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "paymentId": payment["id"],
        }
        if event_type == "PaymentSucceeded":
            event.update({"amount": payment["amount"], "method": payment["method"]})
        else:
            event["reason"] = reason or "Payment synchronization failed."
        return event

    @app.get("/health")
    def health():
        with connect() as db:
            db.execute("SELECT 1")
        return {"status": "ok", "service": "payments", "ordersUrl": orders_url,
                "authValidation": bool(auth_url)}

    @app.get("/api/payments", response_model=list[Payment], dependencies=[Depends(authenticate)])
    def list_payments():
        with connect() as db:
            return [dict(row) for row in db.execute(SELECT + " ORDER BY created_at DESC, id DESC")]

    @app.get("/api/payments/order/{orderId}", response_model=Payment, dependencies=[Depends(authenticate)])
    def payment_by_order(orderId: str):
        with connect() as db:
            row = db.execute(SELECT + " WHERE order_id = ?", (orderId,)).fetchone()
        if row is None:
            raise HTTPException(404, f"Payment not found for order: {orderId}")
        return dict(row)

    @app.post("/api/payments", response_model=Payment, status_code=201, dependencies=[Depends(authenticate)])
    def process_payment(body: PaymentCreate, request: Request):
        authorization = request.headers.get("authorization")
        url = orders_url + "/api/orders/" + quote(body.orderId, safe="")
        # Un seul paiement par commande, y compris en cas d'appels simultanés.
        with connect() as db:
            if db.execute("SELECT id FROM payments WHERE order_id = ?", (body.orderId,)).fetchone():
                raise HTTPException(409, "Payment already attempted for this order.")
            order = get_order(url, body.orderId, authorization)
            if order["status"] != "PENDING_PAYMENT":
                raise HTTPException(409, "Order is not awaiting payment.")
            amount = total(order)
            db.execute("INSERT INTO payments VALUES (?, ?, ?, ?, 'PENDING', ?)",
                       (str(uuid4()), body.orderId, amount, body.method,
                        datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")))

        try:
            with connect() as db:
                # Relecture pour détecter une modification avant le PATCH.
                order = get_order(url, body.orderId, authorization)
                if order["status"] != "PENDING_PAYMENT" or total(order) != amount:
                    raise HTTPException(502, "Order changed before payment confirmation.")
                shipment_message = shipment_requested(order, body.orderId)
                updated = remote("PATCH", url + "/status", authorization, "Orders", json={"status": "PAID"})
                if updated.get("id") != body.orderId or updated.get("status") != "PAID":
                    raise HTTPException(502, "Orders did not confirm status PAID.")
                db.execute("UPDATE payments SET status = 'SUCCESS' WHERE order_id = ?", (body.orderId,))
                payment = dict(db.execute(SELECT + " WHERE order_id = ?", (body.orderId,)).fetchone())
                db.execute(
                    "INSERT INTO rabbit_outbox(message_id, order_id, payload, created_at) VALUES (?, ?, ?, ?)",
                    (shipment_message["messageId"], body.orderId,
                     json.dumps(shipment_message, ensure_ascii=False), payment["createdAt"]),
                )
                event = payment_event(payment, "PaymentSucceeded")
                db.execute(
                    "INSERT INTO kafka_outbox(event_id, order_id, payload, created_at) VALUES (?, ?, ?, ?)",
                    (event["eventId"], body.orderId, json.dumps(event, ensure_ascii=False), payment["createdAt"]),
                )
                return payment
        except Exception as exc:
            # L'intention est déjà durable ; aucun échec du PATCH ne reste SUCCESS.
            with connect() as db:
                row = db.execute(
                    "SELECT id, order_id AS orderId, amount, method, status, created_at AS createdAt "
                    "FROM payments WHERE order_id = ?", (body.orderId,)
                ).fetchone()
                if row is not None:
                    payment = dict(row)
                    db.execute("UPDATE payments SET status = 'FAILED' WHERE order_id = ?", (body.orderId,))
                    event = payment_event(payment, "PaymentFailed",
                        str(exc.detail) if isinstance(exc, HTTPException) else "Payment synchronization failed.")
                    db.execute(
                        "INSERT INTO kafka_outbox(event_id, order_id, payload, created_at) VALUES (?, ?, ?, ?) "
                        "ON CONFLICT(event_id) DO NOTHING",
                        (event["eventId"], body.orderId, json.dumps(event, ensure_ascii=False), payment["createdAt"]),
                    )
            raise

    return app


app = create_app()
