# Vérifier Payments seul dans Docker Desktop

Depuis la racine du dépôt dans PowerShell, utiliser le contexte local docker-desktop. Prévoir un cluster Docker Desktop en cours d'exécution, kubectl et l'environnement Python du projet. Le test crée le namespace payments-test et refuse de réutiliser un namespace existant.

~~~powershell
kubectl --context docker-desktop get nodes
.\.venv\Scripts\python.exe k8s\test_local.py check
.\.venv\Scripts\python.exe k8s\test_local.py test
kubectl --context docker-desktop -n payments-test get pods,svc -o wide
~~~

Le mode check est hors ligne. Le mode test déploie trois réplicas avec la même image Payments, un PostgreSQL éphémère, Orders simulé et NGINX. Le paiement de démonstration doit retourner 201 puis 409 au second essai. Sur 60 requêtes, les poids 3/2/1 donnent une cible de 30/20/10. Le script vérifie que les trois adresses répondent, supprime un Pod Payments du test, attend son remplacement, lit le paiement sur chaque réplica et recharge les adresses NGINX. Conserver les sorties pour le compte rendu.

Ce scénario isolé désactive JWT, mTLS et la consommation des annulations. Les messages restent dans les outbox, avec des avertissements de livraison attendus en l'absence de Kafka et RabbitMQ. Il ne mesure pas la réplication de PostgreSQL. Ne pas exposer ce namespace sur Internet.

## Lab 9

Après le test à trois réplicas, vérifier la disponibilité des métriques. Si top échoue, vérifier Metrics Server avant d'activer le HPA. Le mode hpa bascule NGINX sur le Service payments pour suivre les changements de réplicas.

~~~powershell
kubectl --context docker-desktop -n payments-test top pods
.\.venv\Scripts\python.exe k8s\test_local.py hpa
kubectl --context docker-desktop -n payments-test get hpa -w
~~~

Dans un deuxième terminal, ouvrir le tunnel local suivant. Le Service Payments reste utilisable lorsque le nombre de Pods varie. Relancer le tunnel si le Pod NGINX redémarre.

~~~powershell
kubectl --context docker-desktop -n payments-test port-forward svc/payments-nginx 18085:8080
~~~

Dans un troisième terminal PowerShell 7, lancer successivement les deux charges. Noter les mesures CPU et les réplicas observés. Les valeurs 1 et 4 sont théoriques pour les charges de l'énoncé, sans garantie de les reproduire avec ces requêtes. Les poids fixes du Lab 7 ne sont utilisés que lors du test initial.

~~~powershell
./k8s/load.ps1 -Workers 1 -Seconds 120
./k8s/load.ps1 -Workers 12 -Seconds 120
~~~

## Diagnostic et nettoyage

Sur le cluster Docker Desktop de cet essai, le certificat de kubelet utilise le nom du nœud. Si son IP change après redémarrage, lancer `./k8s/refresh-metrics.ps1` dans PowerShell 7. Ce script vérifie la configuration existante et actualise uniquement l’adresse associée au nom du nœud. Il ne remplace pas le certificat. Après recréation complète du cluster, réinstaller Metrics Server et vérifier le nouveau certificat.

~~~powershell
kubectl --context docker-desktop -n payments-test get events --sort-by=.metadata.creationTimestamp
kubectl --context docker-desktop -n payments-test logs -l app=payments --tail=20
~~~

Après avoir conservé les preuves, arrêter les tunnels avec Ctrl+C. La commande suivante supprime le namespace de test entier et ses données temporaires. Vérifier qu'aucune autre ressource n'y a été ajoutée.

~~~powershell
.\.venv\Scripts\python.exe k8s\test_local.py clean
~~~
