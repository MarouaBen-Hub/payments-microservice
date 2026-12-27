# Payments • Labs 3–9

Microservice de simulation FastAPI, port 8085. Le contrat de référence est le fichier V16.
La branche V9 fournit les premiers relais RabbitMQ et Kafka. Les fichiers texte V4 et les résultats historiques ne constituent pas une validation de cette version.

## Exécuter la démo isolée

Docker Desktop en mode Linux, PowerShell depuis la racine. Utiliser un nouveau projet Compose pour chaque essai car la commande de démonstration ne peut être encaissée qu’une fois. Garder le même mot de passe pour réutiliser un volume.

~~~powershell
$env:PAYMENTS_PASSWORD = [guid]::NewGuid().ToString('N')
$env:RABBITMQ_URL = 'amqp://rabbitmq'
$env:COMPOSE_PROJECT_NAME = 'paydemo' + (Get-Random)
docker compose -f compose.yaml -f compose.test.yaml config -q
docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait
Get-Content integration/check.py -Raw | docker compose -f compose.yaml -f compose.test.yaml exec -T payments python -
docker compose -f compose.yaml -f compose.test.yaml down
~~~

Cette démo désactive JWT sur une pile locale et monte un double Orders. Elle utilise PostgreSQL, RabbitMQ et Kafka. Le contrôle consomme un message de test et annule la commande. Ne jamais le lancer sur la pile partagée. La documentation interactive est sur http://127.0.0.1:8085/docs.

## Contrat HTTP et intégration

| Méthode | Chemin | Permission |
|---|---|---|
| GET | /api/payments | payments.read |
| GET | /api/payments/order/{orderId} | payments.read |
| POST | /api/payments | payments.write et propriétaire, ou payments.write avec payments.manage |
| POST | /api/payments/order/{orderId}/refund | payments.refund avec JWT |
| GET | /live et /health | Sondes publiques |

Envoyer {"orderId":"order-123","method":"CARD"} ou CASH. Le montant vient exclusivement du total Orders. Conserver total numérique pour les anciens consommateurs pendant toute transition de prix. La création renvoie 201, une demande invalide 400, une commande absente 404 et une seconde tentative terminée 409. Après un délai dépassé, relire l’état avant de répéter la même requête. Une intention PENDING réutilise le même identifiant. Ne jamais rejouer un débit externe.

Pour la pile du groupe, ajouter compose.yaml comme fichier complémentaire après le Compose de la branche infraStructure, avec un chemin absolu pour le contexte de construction si nécessaire. Utiliser --no-build après téléchargement de l’image. Le DNS Compose résout order:8084, payments:8085, kafka:29092 et rabbitmq:5672. Le frontend utilise la Gateway sur localhost:8180. Le routage actuel est statique. Une instance Eureka et sa configuration nécessitent une intégration d’équipe.

Recopier .env.example dans .env et renseigner les valeurs locales. Le compte RabbitMQ doit avoir accès au vhost et à shipping_requests. Utiliser un mot de passe PostgreSQL aléatoire compatible URL. La pile commune doit fournir Orders, RabbitMQ et Kafka. Ne pas utiliser compose.test.yaml dans cette pile.

## Données et compensation

L’index unique order_id et le verrou PostgreSQL sérialisent les tentatives concurrentes. La transaction de succès écrit aussi les deux outbox. Les relais assurent une livraison au moins une fois. Dédupliquer côté Shipping par messageId et orderId, côté Analytics par eventId. Les évènements PaymentSucceeded et PaymentFailed sont envoyés sur payments avec la clé orderId. ShipmentRequested est persistant sur shipping_requests. OrderCancelled sur orders déclenche le remboursement idempotent. L’évènement complémentaire PaymentRefunded doit être pris en charge par Analytics pour déduire le montant du chiffre d’affaires. La coordination de l’annulation et du stock appartient à Orders.

En local, sans DATABASE_URL, le stockage utilise SQLite. Pour migrer, arrêter les écritures et les relais, sauvegarder le fichier SQLite, préparer une base PostgreSQL vide, définir DATABASE_URL et exécuter python migrate.py data/payments.db. L’import vérifie les compteurs et la somme dans une transaction. Comparer les statuts et les commandes avant de basculer. Conserver la source en lecture seule. Le Compose de test ne configure pas de réplica PostgreSQL. Pour la haute disponibilité, utiliser un primaire avec réplication synchrone et bascule contrôlée.

## Sécurité

L’image exige JWT par défaut. Configurer JWT_ISSUER, JWT_AUDIENCE et JWKS_URL avec Keycloak. Les clés publiques RS256 sont mises en cache. Les permissions sont lues dans scope. Réserver payments.read au comptable ou aux lecteurs habilités à consulter toutes les transactions. Créer un client public Keycloak avec Authorization Code et PKCE S256, une URI de retour exacte, une audience payments et le seul scope métier payments.read. Vérifier GET 200 et remboursement 403, puis relire le paiement. Ne jamais fournir de secret au navigateur.

Configurer ORDERS_URL en HTTPS avec ORDERS_CA, ORDERS_CERT et ORDERS_KEY pour présenter un certificat client. Pour les écritures, ORDERS_TOKEN_FILE peut pointer vers un jeton de service renouvelé par le déploiement. Sinon l’en-tête reçu est transmis. Le serveur Orders doit vérifier l’identité de Payments. Pour le trafic entrant, terminer mTLS dans le proxy du cluster. Les certificats et le provisionnement du fournisseur d’identité relèvent de l’environnement partagé.

## Kubernetes

Dans le namespace cible, fournir payments-config (DATABASE_URL PostgreSQL, ORDERS_URL HTTPS, RABBITMQ_URL, KAFKA_BOOTSTRAP_SERVERS, JWT_ISSUER, JWKS_URL et JWT_AUDIENCE) et payments-client-tls (tls.crt, tls.key et ca.crt). Installer Metrics Server et vérifier les droits de téléchargement de l’image.

~~~powershell
kubectl -n payments-lab apply -f k8s/payments.yaml
kubectl -n payments-lab rollout status deployment/payments
kubectl -n payments-lab get pods -o wide
./k8s/nginx.ps1 -Namespace payments-lab
kubectl -n payments-lab port-forward service/payments-nginx 18085:8080
~~~

Dans un autre terminal PowerShell 7, lancer ./k8s/load.ps1 -Workers 1 puis -Workers 12 et observer kubectl -n payments-lab top pods et kubectl -n payments-lab get hpa -w. Le HPA vise 70 % de 200m. Avec trois Pods, 40m donne 20 % et un Pod souhaité, 180m donne 90 % et quatre Pods souhaités. Ce sont des prévisions. La stabilisation et les mesures déterminent le résultat réel.

Le script NGINX lit les IP prêtes et donne des poids 3, 2, 1 pour simuler des capacités différentes. Observer X-Payments-Pod sur /live. Régénérer après remplacement ou changement de nombre de Pods. Le Service ClusterIP reste le chemin stable. RollingUpdate évite de doubler toute la capacité comme Blue/Green. Canary exige un routage de versions. En cas d’incident, utiliser kubectl -n payments-lab rollout undo deployment/payments avec un schéma compatible.

## Tests locaux Python

~~~powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m unittest test_payment test_contract
~~~

Exécuter les tests dans un environnement sans variables de production. Les tests utilisent un double HTTP Orders, des clés RSA éphémères et une base temporaire.

### Client comptable
Configurer le retour exact http://127.0.0.1:8765/callback côté Keycloak. Définir JWT_ISSUER, ACCOUNTANT_CLIENT_ID et PAYMENTS_API (URL HTTPS de base de la Gateway) dans le terminal. Exécuter python integration/accountant.py. Le navigateur ouvre la connexion et le client affiche seulement le statut HTTP et le nombre de transactions. Aucun jeton n’est sauvegardé.
