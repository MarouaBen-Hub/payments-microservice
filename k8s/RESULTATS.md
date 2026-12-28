# Payments — validation Kubernetes des 27 et 28 décembre 2026

Le 27 décembre, le cluster Kind de Docker Desktop (Kubernetes 1.36.1, un nœud) a exécuté l’image `maroua2026/payments-microservice:16.0.0` dans le namespace `payments-test`. Les trois réplicas partageaient PostgreSQL. Orders était simulé. Les [instructions de reproduction](TEST-LOCAL.md) décrivent la configuration isolée.

## Lab 7 — paiement et remplacement d’un Pod

| Contrôle | Observation |
|---|---|
| Paiement de 249,90 | HTTP 201 |
| Seconde tentative pour la même commande | HTTP 409 |
| NGINX avant suppression, 60 requêtes | 30 / 20 / 10 pour les poids 3 / 2 / 1 |
| Suppression d’un Pod | Un nouveau Pod a remplacé le Pod supprimé. Trois réplicas sont redevenus prêts. |
| Relecture après remplacement | Les trois réplicas ont renvoyé le même identifiant de paiement. |
| NGINX après actualisation des IP, 60 requêtes | 30 / 20 / 10 |

Le Deployment assure le remplacement. Le script met à jour les IP de NGINX après ce remplacement. Cette expérience ne démontre ni la continuité pendant la panne ni la reprise après perte de PostgreSQL.

## Lab 9 — adaptation à la charge

Le HPA vise 70 % de la demande de 200 mCPU par Pod, avec 1 à 6 réplicas. La fenêtre de stabilisation à la baisse a été réduite à 45 secondes dans le namespace de test uniquement.

| Mesure | CPU moyen rapporté à la demande | Réplicas indiqués par le HPA |
|---|---:|---:|
| Avant la charge, à 68 s | 9 % | 3 |
| Après 85 s de trafic, à 2 min 35 s | 124 % | 6 |
| Au repos le 28 décembre, après redémarrage de Docker | 16 % | 1 |

Le 28 décembre, après trois redémarrages du conteneur Payments pendant la reprise du DNS et de PostgreSQL, le Pod est redevenu prêt. L’adresse du nœud a changé. Après actualisation de cette adresse dans Metrics Server, la collecte CPU a repris avec vérification TLS. NGINX a renvoyé HTTP 200 via le Service Kubernetes. Le délai exact de retour de six à un réplica n’a pas été mesuré.

Huit tâches concurrentes dans le conteneur Orders simulé ont envoyé des requêtes GET à `http://payments:8085/live` via le Service Kubernetes. Le test a compté **19 088 réponses HTTP 200**. Ce chiffre mesure la sonde de vie, pas le débit des paiements. Le nombre total d’erreurs réseau n’a pas été mesuré.

La charge réelle a atteint la limite de six réplicas. Les exemples de l’énoncé partent de trois réplicas et prévoient un réplica à 40 mCPU et quatre à 180 mCPU. Ces deux niveaux précis n’ont pas été imposés pendant l’essai.

## Périmètre

Le 28 décembre, une nouvelle exécution du Lab 7 dans le namespace isolé `payments-test-1601` a utilisé l’image `16.0.1`. Les réponses 201 et 409, la répartition 30/20/10 avant et après remplacement et la lecture du même paiement sur les trois Pods ont été confirmées. Les mesures de charge ci-dessus concernent la version 16.0.0.

Les tests Kubernetes isolés désactivent JWT et mTLS, sans broker Kafka ni RabbitMQ. L’intégration avec les services de l’équipe reste distincte. Le certificat public utilisé par Metrics Server correspond au nœud local et peut changer lors d’une recréation du cluster.
