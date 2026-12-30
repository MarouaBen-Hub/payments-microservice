# Payments · E-commerce MSOA

**Maroua Benmijou · Microservice de paiement simulé · Contrat d’équipe V16 · Labs 2 à 9**

[Image Docker Hub](https://hub.docker.com/r/maroua2026/payments-microservice/tags) · [Tests Kubernetes](k8s/RESULTATS.md) · [Reproduire les tests](k8s/TEST-LOCAL.md) · [Configuration](.env.example)

Payments lit le total chez Orders, enregistre la tentative dans PostgreSQL et demande la transition vers `PAID`. Après confirmation, Payments déclenche la livraison par RabbitMQ et publie le résultat dans Kafka. Aucun numéro de carte ni débit bancaire réel n’est traité.

## 1. Intégration par le Team Leader

| Élément | Valeur |
|---|---|
| Image à utiliser | `maroua2026/payments-microservice:payments-v1.2.0` |
| Adresse réseau Docker | `http://payments:8085` |
| Entrée du navigateur | `http://localhost:8180/api/payments` via Gateway |
| Dépendances | `order:8084`, `rabbitmq:5672`, `kafka:29092`, `payments-db:5432` |
| Base logique | PostgreSQL 16, `payments_db`, volume `payments-data` |
| Sondes | `GET /live` pour le processus, `GET /health` pour la base |
| Documentation générée | [Swagger UI](http://localhost:8085/docs) et [OpenAPI JSON](http://localhost:8085/openapi.json) après démarrage |

Le [Compose collectif](https://github.com/elaazzaouimohamed/Project-of-microservice/blob/635a53ab9339e17ec18aea99877288cc77e77759/msoa-spring-mvc/infra/compose.yaml) définit déjà Payments. Utiliser sa configuration telle quelle pour les essais d’équipe. Le [code source de référence](https://github.com/elaazzaouimohamed/Project-of-microservice/tree/635a53ab9339e17ec18aea99877288cc77e77759/msoa-spring-mvc/team-services/payments) correspond au commit 635a53a.

| Publication | Référence |
|---|---|
| Image collective | `mohamedelaazzaoui00/project-of-microservice:payments-v1.2.0` |
| Image individuelle | `maroua2026/payments-microservice:payments-v1.2.0` |

Les deux dépôts publient la même image sous le tag `payments-v1.2.0`. Ce tag identifie la livraison collective. Swagger affiche `16.0.1`, la version déclarée par FastAPI pour le contrat v16.

Pour télécharger et afficher l’image individuelle dans PowerShell, exécuter les commandes suivantes.

```powershell
docker pull maroua2026/payments-microservice:payments-v1.2.0
docker image ls maroua2026/payments-microservice:payments-v1.2.0
```

Pour les essais collectifs, exécuter ces commandes depuis le dossier `msoa-spring-mvc/infra` du dépôt d’équipe, avec les dépendances déjà démarrées.

```powershell
docker compose pull payments
docker compose up -d payments
docker compose ps payments
```

Le [Compose individuel](compose.yaml) fournit Payments et une base dédiée pour un environnement distinct. Ne pas le superposer au Compose collectif. Voir la section 2 pour un essai local sans configuration d’équipe.

| Variable | Utilisation |
|---|---|
| `PAYMENTS_PASSWORD` | Mot de passe PostgreSQL aléatoire compatible URL, obligatoire dans Compose |
| `RABBITMQ_URL` | URI AMQP du groupe. Exemple de format `amqp://lab:MOT_DE_PASSE_ENCODE@rabbitmq:5672/`. Utiliser la valeur de `LAB_RABBIT_PASSWORD` encodée pour une URI. |
| `ORDERS_URL` | Par défaut `http://order:8084` dans Compose |
| `KAFKA_BOOTSTRAP_SERVERS` | `kafka:29092` dans Compose. Créer les topics `orders` et `payments` avant les tests. |
| `REQUIRE_JWT`, `JWT_ISSUER`, `JWKS_URL`, `JWT_AUDIENCE` | JWT obligatoire dans l’image. Utiliser l’émetteur exact de Keycloak, les clés accessibles depuis le conteneur et l’audience du déploiement (`msoa-api` dans la pile commune, `payments` par défaut en local). |
| `ORDERS_OAUTH_TOKEN_URL` | Dans la pile commune, `http://keycloak:8080/realms/msoa/protocol/openid-connect/token`. Utiliser HTTPS hors du réseau de laboratoire. |
| `ORDERS_OAUTH_CLIENT_ID`, `ORDERS_OAUTH_CLIENT_SECRET` | Client confidentiel `msoa-payments-internal` avec rôle PAYMENTS. Le Compose collectif injecte le secret depuis `MSOA_PAYMENTS_SECRET`. Ne jamais le versionner. |
| `REGISTRY_URL` | Facultatif. Si le registre HTTP du Lab 5 existe, Payments envoie `POST /registry/register` avec `name` et `address` au démarrage puis chaque minute. `REGISTRY_NAME` et `PAYMENTS_ADDRESS` valent par défaut `payments` et `http://payments:8085`. |

La branche commune examinée utilise une route statique vers le nom DNS Docker. Laisser `REGISTRY_URL` vide dans cette configuration. Le registre et le routage dynamique restent sous la responsabilité de la Gateway. Pour un essai isolé sans Keycloak, utiliser le scénario de la section 2. Ne pas exposer une pile sans authentification.

### Parcours global à vérifier

Créer une commande réelle dans le service Orders en `PENDING_PAYMENT`, avec un total numérique, un `userId` et un objet `customer` contenant `name`, `address` et `city`. Utiliser son identifiant à la place de `order-123`. Le jeton du propriétaire doit permettre l’écriture. Un lecteur habilité vérifie ensuite le paiement.

```powershell
$api = 'http://localhost:8180/api/payments'
$body = @{orderId='order-123'; method='CARD'} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri $api -ContentType 'application/json' -Body $body -Headers @{Authorization="Bearer $env:PAYMENTS_WRITE_TOKEN"}
Invoke-RestMethod "$api/order/order-123" -Headers @{Authorization="Bearer $env:PAYMENTS_READ_TOKEN"}
```

Vérifier un paiement `SUCCESS`, une commande `PAID`, une seule expédition et un évènement `PaymentSucceeded`. Répéter le POST donne 409. Annuler via Orders selon les règles de Shipping et vérifier `REFUNDED`. Analytics doit prendre en compte `PaymentRefunded` pour le revenu net.

## 2. Démonstration indépendante et tests

Prérequis : Docker Desktop en mode Linux, PowerShell, port 8085 libre. Depuis la racine de ce dépôt, le fichier [compose.test.yaml](compose.test.yaml) ajoute un double Orders, Kafka et RabbitMQ. Les valeurs générées sont réservées à cet essai. Ne pas utiliser ce fichier dans la pile commune.

```powershell
$env:PAYMENTS_PASSWORD = [guid]::NewGuid().ToString('N')
$env:RABBITMQ_URL = 'amqp://rabbitmq'
$env:COMPOSE_PROJECT_NAME = 'paydemo' + (Get-Random)
docker compose -f compose.yaml -f compose.test.yaml up -d --pull missing --no-build --wait
Get-Content integration/check.py -Raw | docker compose -f compose.yaml -f compose.test.yaml exec -T payments python -u -
docker compose -f compose.yaml -f compose.test.yaml down
```

Le contrôle [integration/check.py](integration/check.py) consomme un message RabbitMQ et annule une commande fictive. Employer une pile neuve par essai. La commande `down` conserve le volume PostgreSQL.

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m unittest test_payment test_contract
.venv/Scripts/python smoke_test.py
docker build -t maroua2026/payments-microservice:payments-v1.2.0 .
```

Exécuter les tests Python sans variables de production. Le mode local utilise SQLite si `DATABASE_URL` est absent. Pour exécuter directement le serveur après installation, utiliser `.venv/Scripts/python -m uvicorn main:app --port 8085`. Le mode Python sans configuration d’identité est réservé au développement local.

## 3. Contrat REST et décisions métier

| Méthode et route | Résultat | Permission |
|---|---|---|
| GET `/api/payments` | 200, tableau éventuellement vide | `payments.read` |
| GET `/api/payments/order/{orderId}` | 200 ou 404 | `payments.read` |
| POST `/api/payments` | 201, objet Payment | `payments.write` et propriétaire, ou `payments.write` avec `payments.manage` |
| POST `/api/payments/order/{orderId}/refund` | Extension de compensation idempotente | `payments.refund` avec JWT |

Exemple de requête : `{"orderId":"order-123","method":"CARD"}`. Les méthodes autorisées sont `CARD` et `CASH`. La réponse comporte `id`, `orderId`, `amount`, `method`, `status` et `createdAt`. Un montant fourni par le navigateur est rejeté. Exemple d’erreur : `{"message":"Payment already attempted for this order.","status":409}`.

| Code | Interprétation |
|---|---|
| 400 | Corps invalide ou champ supplémentaire |
| 401 / 403 | Jeton absent ou invalide / droits insuffisants |
| 404 | Commande ou paiement introuvable |
| 409 | Doublon, commande inéligible ou refus simulé |
| 502 / 503 | Réponse Orders incohérente, dépendance ou stockage indisponible |

**Évolution V3 à V16.** Les trois routes historiques sont conservées. V9 introduit les échanges asynchrones, V12 le routage via la Gateway, V14 le déploiement Kubernetes et V16 les contraintes de données et de sécurité. Le fichier V16 fait référence pour les ajouts des derniers labs malgré son ancien en-tête.

## 4. Choix d’architecture par lab

### Labs 2 et 3 · limites du service et compatibilité

FastAPI fournit la validation Pydantic et le contrat OpenAPI. Payments possède ses transactions, Orders possède la commande et son total. Cette séparation permet au Catalog de faire évoluer `price` vers un objet multidevise sans changer le POST Payments tant que Orders conserve `total` numérique. Le calcul utilise Decimal et un arrondi au centime. Toute nouvelle devise doit être convenue en amont. Payments ne réalise aucune conversion implicite.

### Lab 4 · REST, RabbitMQ et Kafka

| Flux | Pourquoi ce mécanisme |
|---|---|
| GET Orders puis PATCH `/api/orders/{id}/status` avec `{"status":"PAID"}` | REST fournit une réponse immédiate avant de confirmer le paiement. Le gRPC de consultation du stock concerne Orders et Inventory. |
| `ShipmentRequested` vers `shipping_requests` | RabbitMQ distribue le travail de livraison à un consommateur. La file durable, les messages persistants et la confirmation de publication permettent une reprise après indisponibilité. |
| `PaymentSucceeded`, `PaymentFailed`, `PaymentRefunded` sur `payments` | Kafka permet à Analytics de relire l’historique. La clé est `orderId`. Les évènements contiennent notamment `eventId`, `occurredAt` et `paymentId`. |
| `OrderCancelled` depuis `orders` | Le groupe `payments` traite la compensation et valide les offsets après écriture en base. Une répétition ne crée pas de second remboursement. |

Les tables outbox conservent les messages dans la même transaction que le changement de statut. Des relais indépendants évitent qu’une panne RabbitMQ retarde Kafka. Les verrous consultatifs PostgreSQL limitent la publication concurrente entre Pods. Une panne après publication et avant marquage peut produire un doublon. Shipping doit dédupliquer par `messageId` et `orderId`, Analytics par `eventId`.

### Labs 5 et 6 · réseau et conteneurs

Le navigateur accède à une seule Gateway. Le DNS interne permet à Payments de contacter Orders sans connaître l’adresse réseau du poste. Le [Dockerfile](Dockerfile) utilise Python 3.12 slim, un utilisateur non privilégié et une liste explicite de fichiers. Les dépendances sont installées avant le code pour réutiliser le cache. Les bibliothèques binaires sont disponibles sous forme de roues Python, donc aucun compilateur à retirer par un second étage de construction. Les secrets, bases locales et tests sont exclus de l’image.

### Lab 7 · disponibilité

Le [Deployment](k8s/payments.yaml) démarre avec trois réplicas, un Service ClusterIP et des sondes distinctes. Le remplacement progressif autorise un Pod supplémentaire et zéro indisponibilité planifiée. Il demande moins de capacité que deux environnements Blue/Green complets. Une stratégie Canary demanderait un routage entre versions. En cas de régression, `kubectl rollout undo deployment/payments` restaure la révision précédente si le schéma reste compatible.

Les poids NGINX 3/2/1 modélisent trois capacités différentes. Le test actualise les adresses après remplacement du Pod. En mode HPA, NGINX passe par le Service stable. Voir le [guide Kubernetes](k8s/TEST-LOCAL.md).

### Lab 8 · PostgreSQL et Saga

Les réplicas partagent une base logique PostgreSQL dédiée. `NUMERIC(14,2)`, la contrainte unique sur `order_id` et les verrous de ligne protègent les écritures concurrentes. Pour une installation haute disponibilité, privilégier un primaire avec réplication synchrone afin de limiter la perte de paiements acquittés, au prix d’une latence supplémentaire. La démo ne déploie qu’un primaire. Le volume protège les redémarrages, pas la perte du serveur.

Orders orchestre la Saga. Payments écrit une intention `PENDING`, vérifie à nouveau la commande et confirme le paiement. Une réponse perdue entraîne une relecture. Si le résultat demeure inconnu, répéter la même commande et la même méthode conserve l’identifiant. Un échec confirmé passe à `FAILED`. Le simulateur accepte côté serveur `SIMULATE_DECLINE_ORDER_ID` pour tester un refus définitif. Dans ce cas seulement, Payments appelle `POST /api/orders/{id}/payment-failed`. La notification reste en base jusqu’à confirmation de l’annulation. Orders pilote la libération du stock. Une annulation après encaissement déclenche un remboursement. Analytics construit le modèle de lecture du tableau de bord.

**Migration SQLite vers PostgreSQL.** Arrêter les écritures et les relais. Sauvegarder le fichier SQLite, créer une base PostgreSQL vide et définir `DATABASE_URL` pour une connexion accessible depuis le processus d’import. Exécuter `.venv/Scripts/python migrate.py data/payments.db` avant le démarrage de Payments. [migrate.py](migrate.py) lit la source en lecture seule, préserve les identifiants et les outbox, refuse une cible non vide et vérifie les nombres de lignes et la somme des montants avant validation. Comparer les statuts et les références avant bascule. Conserver la sauvegarde. Aucun fichier SQLite utilisateur n’a été fourni avec le dépôt.

### Lab 9 · charge, JWT, mTLS et OAuth 2.0

Le HPA ajuste horizontalement les réplicas de 1 à 6. La demande CPU est de 200 mCPU par Pod et la cible de 70 %, soit 140 mCPU. Avec trois réplicas, la formule `ceil(3 × CPU moyen / 140)` prévoit un Pod à 40 mCPU et quatre à 180 mCPU. Les [mesures réelles](k8s/RESULTATS.md) distinguent les charges mesurées des scénarios théoriques.

Le service valide localement les JWT RS256 à partir des clés publiques JWKS mises en cache. Il vérifie émetteur, audience, expiration, sujet et date de validité si présente. La portée `payments.read` donne accès à l’ensemble des transactions. La réserver aux lecteurs habilités. Les lectures chez Orders conservent le jeton du client. Pour les écritures, [ServiceToken](service_token.py) demande à Keycloak une identité technique via OAuth 2.0 Client Credentials. Le jeton est mis en cache sous verrou et renouvelé à la prochaine demande dès 15 secondes avant expiration. Une indisponibilité de l’émetteur renvoie 503 sans transmettre le jeton client à sa place. Si le point de terminaison OAuth est absent, le service peut lire `ORDERS_TOKEN_FILE`. Sans ces deux configurations, le jeton entrant ne suffit pas pour le rôle PAYMENTS. Les notifications différées ne stockent pas le jeton client.

Pour le mTLS sortant, définir une URL Orders HTTPS et monter les fichiers `ORDERS_CA`, `ORDERS_CERT` et `ORDERS_KEY`. Dans Kubernetes, fournir le Secret `payments-client-tls` avec `ca.crt`, `tls.crt`, `tls.key` et le Secret `payments-config` avec les URL, l’accès PostgreSQL, les brokers et les paramètres JWT. Le proxy d’entrée et Orders doivent vérifier les identités des services. La configuration partagée et les certificats réels ne sont pas inclus.

Pour utiliser [compose.mtls.yaml](compose.mtls.yaml), ajouter ce fichier en dernier avec -f, définir ORDERS_HTTPS_URL et PAYMENTS_TLS_DIR (chemin absolu hors dépôt). Le dossier doit contenir ca.crt, tls.crt, tls.key et token, lisibles par le compte 10001. Le fichier token ne sert que si le client OAuth est désactivé. Dans ce cas, l’infrastructure doit le renouveler.

Le [client comptable](integration/accountant.py) utilise Authorization Code avec PKCE S256 pour ne pas distribuer de secret au partenaire. Configurer un client public Keycloak, le retour exact `http://127.0.0.1:8765/callback`, l’audience `payments` et le seul droit métier `payments.read`. Définir `JWT_ISSUER`, `ACCOUNTANT_CLIENT_ID` et `PAYMENTS_API` en HTTPS pour les deux URL. Lancer `python integration/accountant.py`.

## 5. Validation et limites

| Essai | Résultat observé |
|---|---|
| Tests Python | 29 réussis, y compris enregistrement sur un registre simulé, concurrence, reprises, validation JWT et permissions |
| Comptable simulé avec `payments.read` | GET 200, POST de paiement 403, remboursement 403, état inchangé |
| Test HTTP local | Création 201, commande PAID, consultation et refus du doublon 409 |
| OAuth technique | Tests simulés du cache, du renouvellement anticipé, des identités GET/PATCH et de la réponse 503 en cas de panne |
| Compose | PostgreSQL, Kafka et RabbitMQ réels. Orders simulé. Livraison reçue, remboursement après annulation et refus définitif confirmés. |
| Migration | Import validé sur des données fictives. Aucune migration de données personnelles revendiquée. |
| Kubernetes | [Compte rendu des tests de charge et de résilience](k8s/RESULTATS.md) |

Le dossier [Kubernetes](k8s/RESULTATS.md) conserve les mesures historiques avec les versions réellement testées. La vérification individuelle du client technique utilise un fournisseur simulé. Les essais avec le véritable Keycloak, les certificats et les autres services relèvent du déploiement collectif.
