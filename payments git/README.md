# Microservice Payments — TP E-commerce MSOA

API REST Python de simulation des paiements, alignée sur le contrat d'équipe v9.
FastAPI, SQLite et HTTPX. Port : **8085**.

## Fonctionnalités

- `GET /api/payments` : lister les paiements.
- `GET /api/payments/order/{orderId}` : consulter le paiement d'une commande.
- `POST /api/payments` : simuler un paiement par `CARD` ou `CASH`.
- Lire le montant auprès d'Orders et faire passer la commande à `PAID` par REST.
- Enregistrer `SUCCESS` après confirmation, ou `FAILED` si la synchronisation échoue.
- Refuser un deuxième paiement pour une même commande avec HTTP 409.
- Autoriser le frontend Vite via CORS, et conserver les données dans SQLite.
- Publier `ShipmentRequested` vers RabbitMQ et les événements de paiement vers Kafka.
- Conserver ces publications dans des outboxes SQLite et les réessayer en arrière-plan.

## Installation et lancement

Prérequis : Python 3.10 ou plus récent. Dans PowerShell, se placer **dans le dossier
qui contient `main.py` et `requirements.txt`**, puis exécuter :

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:ORDERS_URL = 'http://localhost:8084'
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8085
```

Garder le terminal ouvert. Documentation interactive : http://localhost:8085/docs.
SQLite crée `data/payments.db`. Aucune base existante n'est nécessaire dans le dépôt.

## Contrat et communications

Requête de paiement :

```json
{"orderId":"order-123","method":"CARD"}
```

Les deux champs sont obligatoires. Le client n'envoie pas le montant.
Payments lit `GET http://localhost:8084/api/orders/{id}`, vérifie
`PENDING_PAYMENT`, enregistre un paiement `PENDING`, puis appelle
`PATCH /api/orders/{id}/status` avec `{"status":"PAID"}`.

Une réponse 201 contient `id`, `orderId`, `amount` numérique, `method`,
`status: "SUCCESS"` et `createdAt` UTC. Les erreurs utilisent
`{"message":"...","status":400}` avec le code HTTP correspondant.

Après le succès de la mise à jour de commande vers `PAID`, Payments écrit
`ShipmentRequested` pour la file RabbitMQ durable `shipping_requests` et
`PaymentSucceeded` pour le topic Kafka `payments`. Le paiement ne dépend pas
de la disponibilité des brokers : les messages restent en outbox et sont
réessayés jusqu'à confirmation. La livraison est au moins une fois ; Shipping
doit dédoublonner par `orderId`, et les consommateurs Kafka par `eventId`.

Paramètres locaux par défaut : `RABBITMQ_URL=amqp://guest:guest@localhost:5672/`
et `KAFKA_BOOTSTRAP_SERVERS=localhost:9092`. Créer le topic Kafka `payments`
avant le premier usage. Le consommateur Kafka de `OrderCancelled` est
facultatif et désactivé par défaut ; l'activer avec
`KAFKA_CONSUME_ORDER_CANCELLED=true` pour passer un paiement SUCCESS à
REFUNDED. Aucun endpoint REST de remboursement n'est ajouté.

Les tables `rabbit_outbox` et `kafka_outbox` sont ajoutées automatiquement à
la base SQLite existante ; les paiements historiques sont conservés.

## Démonstration autonome

Le fichier `demo_orders.py` est un **double de test**, avec `order-123` préchargée.
Il permet de tester Payments sans attendre le service Orders du groupe.

Terminal A, dans ce dossier :

```powershell
.\.venv\Scripts\python.exe -m uvicorn demo_orders:app --host 127.0.0.1 --port 18084
```

Terminal B, dans ce dossier :

```powershell
$env:ORDERS_URL = 'http://127.0.0.1:18084'
$env:PAYMENT_DB = 'data/demo.db'
$env:AUTH_URL = ''
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8085
```

Terminal C :

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8085/api/payments' -Method Post -ContentType 'application/json' -Body '{"orderId":"order-123","method":"CARD"}'
Invoke-RestMethod -Uri 'http://127.0.0.1:18084/api/orders/order-123'
```

Attendu : paiement `SUCCESS`, montant 249.90, commande `PAID`.
Un deuxième POST renvoie 409. Le double ne remplace pas l'implémentation Orders.

## Tests et résultats

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe smoke_test.py
```

Les journaux fournis montrent une validation v4 historique (**22 tests réussis
le 18 novembre 2026**) et un essai avec deux serveurs HTTP et un double Orders.
Journaux : [tests](test-results.txt), [test HTTP](smoke-results.txt).

La démonstration manuelle du 19 novembre 2026 a confirmé un paiement `SUCCESS`,
la commande `PAID` et le refus du doublon (409), avec le double Orders.
La messagerie v9 et l'intégration avec le vrai Orders du groupe restent à valider.

## Intégration au frontend

Appliquer [la configuration fournie](integration/backend.js) uniquement dans
`src/config/backend.js` du frontend, en conservant les autres choix du groupe.
`ORDERS` et `PAYMENTS` doivent être en `rest` : Python n'accède pas aux commandes
mock stockées dans le navigateur. En v9, le navigateur utilise Gateway sur le
port 8080 ; Payments appelle Orders par son URL interne sur le port 8084.
Les composants React ne sont pas modifiés.

CORS autorise `http://localhost:5173` et `http://127.0.0.1:5173`.
Configurer `CORS_ORIGINS` pour une autre origine.
Configurer `AUTH_URL=http://localhost:8081` pour valider les jetons via
`GET /api/auth/me` quand Auth est opérationnel. Sans cette variable, les essais
locaux fonctionnent sans validation Auth, comme prévu par la phase de TP.

## Limites de synchronisation

Si Orders applique le PATCH mais que sa réponse est perdue, le paiement reste
`FAILED` et une vérification manuelle est nécessaire. Un arrêt brutal peut laisser
`PENDING`. La synchronisation Orders/Payments n'est pas une transaction
distribuée. Les outboxes garantissent la reprise des publications RabbitMQ et
Kafka après redémarrage. Aucun débit bancaire réel n'est effectué.

Guides détaillés : [lancement](LANCEMENT_PAYMENT.txt) et
[résultats](RESULTATS_TESTS_PAYMENT.txt).
