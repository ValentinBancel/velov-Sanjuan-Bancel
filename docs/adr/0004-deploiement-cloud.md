# ADR-0004 : Déploiement cloud de l'API Vélo'v

- Statut : proposé
- Date : 2026-12-08
- Auteurs : binôme b05 (Corentin Sanjuan, Valentin Bancel)

## Contexte
L'API de prédiction tourne aujourd'hui sur une VM de la salle. Il faut la rendre joignable depuis
le cloud AWS, dans la région imposée au compte (eu-north-1). Les contraintes sont les suivantes :
- prédictions à la demande, une station à la fois, avec un SLO de p95 sous 200 ms (runbook) ;
- modèle servi par version : `s3://velov-models-b05/models/v<N>`, vérifié par empreinte SHA-256 au
  démarrage ;
- aucune clé AWS dans l'image ni dans la définition de tâche ;
- budget étudiant, donc un coût qui tombe à presque rien entre les séances ;
- compétences de l'équipe : Docker et FastAPI, déjà en place depuis S2.

Mesure (`docs/couts.md`), 10 usagers pendant 2 minutes depuis la salle : p95 de 140 ms sur Fargate
contre 150 ms sur la VM, 0 % d'erreurs. Le cloud paie environ 45 ms d'aller-retour réseau
salle → Stockholm, mais calcule plus vite.

## Options envisagées
| Option | Avantages | Inconvénients |
|---|---|---|
| A. ECS Fargate, 1 tâche 0,5 vCPU / 1 Go, IP publique | Réutilise l'image Docker de la VM sans la modifier ; pas de serveur à gérer ; rôle de tâche pour lire S3 sans clé ; modèle chargé une fois au démarrage, puis latence stable ; mise à 0 tâche par une seule commande | Coût fixe d'environ 23,50 $/mois s'il reste allumé, même sans trafic ; IP qui change à chaque redémarrage (pas d'ALB ni de DNS) ; mise à l'échelle à configurer soi-même |
| B. AWS Lambda (image conteneur) + URL de fonction | Paiement à la requête, quasi gratuit à faible trafic ; mise à l'échelle automatique | Démarrage à froid : import de scikit-learn, pandas et numpy, plus téléchargement du modèle depuis S3, soit plusieurs secondes, ce qui sort du SLO pour la première requête ; handler à adapter (FastAPI derrière un adaptateur) ; mémoire à surdimensionner pour avoir assez de CPU |
| C. Batch horaire (EventBridge Scheduler → ECS RunTask) qui précalcule les prédictions de toutes les stations | Coût minimal (quelques minutes de calcul par heure) ; pas de service exposé | Ne répond pas au besoin : les prédictions sont à la demande, avec l'état courant fourni par le client ; données périmées jusqu'à une heure ; il faudrait en plus un stockage et une API de lecture |

## Décision
Nous retenons **A, ECS Fargate**. C'est la seule option qui sert les prédictions à la demande dans
le SLO sans modifier le code. L'image est la même que sur la VM : seule la variable `MODEL_URI`
change. Au niveau nominal (1 M de requêtes par mois), le coût de ≈ 23,55 $/mois, soit
≈ 0,024 $ pour 1 000 prédictions, reste acceptable. Entre les séances, le service garde sa
définition mais tourne à 0 tâche, ce qui ramène le coût à quelques centimes (ECR et S3).

## Conséquences
- Plus facile : livrer une nouvelle version. On pousse l'image (tag = commit, tags immuables), on
  copie le modèle sous `models/v<N+1>`, on enregistre une nouvelle révision de la définition de tâche,
  puis on lance `update-service`. Le retour arrière consiste à revenir à la révision précédente.
- Plus difficile : l'adresse n'est pas stable, puisque l'IP publique change à chaque tâche. Il faut
  relancer `scripts/task_ip.sh`, et un client réel aurait besoin d'un ALB, ce qui ajoute environ
  20 $/mois de coût fixe.
- Sécurité : le port 8000 n'est ouvert qu'à l'IP publique de la salle (/32). Le trafic est en HTTP
  clair, sans TLS, ce qui est acceptable en TP mais pas en production.
- À surveiller : les journaux `/velov/b05` (rétention 7 jours), le `runningCount` à 0 en fin de
  séance, et le budget AWS. Le teardown complet est à faire en fin de TP8.

## Ce qui ferait changer d'avis
- **Vers Lambda** : un trafic durablement sous environ 100 000 requêtes par mois, avec une
  tolérance aux démarrages à froid (pas de SLO sur la première requête). En dessous de ce volume,
  le coût fixe de Fargate (≈ 23,50 $) représente plus de 0,20 $ pour 1 000 prédictions.
- **Vers le batch** : si le besoin devient un tableau de bord des prévisions de toutes les stations
  à H+1, rafraîchi chaque heure, au lieu de requêtes à la demande.
- **Vers plus de tâches ou un ALB** : un p95 au-dessus de 200 ms mesuré dans la région, ou une
  charge soutenue au-dessus d'environ 20 req/s par tâche (capacité S5 ramenée à 0,5 vCPU). Il
  faudrait alors une mise à l'échelle automatique sur le CPU, derrière un ALB.
- **Vers ARM64 (Graviton)** : le vCPU ARM coûte 0,0356 $/h contre 0,0445 $/h en x86, soit
  environ 20 % de moins. À adopter si l'image arm64 montre une latence équivalente (Should du TP7).
