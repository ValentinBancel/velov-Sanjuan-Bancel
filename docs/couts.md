# Coûts du déploiement cloud (TP7, EX-22)

Binôme : `b05` · Région : `eu-north-1` (Stockholm) · Date de la mesure : `08/12/2026`

## 1. Mesure

Commande lancée depuis le poste (salle), à la suite contre les deux cibles, même locustfile, même charge :

```bash
locust -f loadtest/locustfile.py --headless -u 10 -r 2 -t 2m --host http://$IP:8000 --csv reports/cloud
locust -f loadtest/locustfile.py --headless -u 10 -r 2 -t 2m --host http://<ip-vm>:8000 --csv reports/vm
```

Image `velov-api-b05:c364301`, modèle `velov-availability` v1 (@champion) servi depuis
`s3://velov-models-b05/models/v1`. Tâche Fargate 0,5 vCPU / 1 Go, x86, 1 tâche.

Origine du modèle : le serveur MLflow n'était pas disponible sur la VM le jour du TP. La v1 a donc été
entraînée, enregistrée et promue `champion` dans un registre MLflow local au poste (`sqlite:///mlflow.db`,
non versionné), puis exportée avec `python -m velov.export --alias champion`. MAE 1,339 contre 1,879 pour
la persistance (EX-05). Ce n'est pas le champion du registre de la VM, qui sert encore la version 0.1.0.

| `/v1/predict`                | VM (salle, même protocole) | Fargate (TP7) |
| ---------------------------- | -------------------------- | ------------- |
| Requêtes                     | 992                        | 1 003         |
| p50 (ms)                     | 69                         | 58            |
| p95 (ms)                     | 150                        | 140           |
| p99 (ms)                     | 190                        | 150           |
| Débit (req/s, toutes routes) | 9,2                        | 9,2           |
| Erreurs (%)                  | 0                          | 0             |

Le débit est le même des deux côtés parce qu'il est fixé par les 10 usagers simulés et leur temps
d'attente. Ce n'est pas la capacité du service : la capacité sous le SLO est d'environ 41 req/s par
cœur en joblib (S5, ADR 0003), donc de l'ordre de 20 req/s pour la tâche à 0,5 vCPU.

**La latence cloud inclut le trajet réseau salle → Stockholm.** Mesure à part, 20 `curl` sur
`/health` depuis le même poste (médianes) :

|                               | Connexion TCP (≈ 1 aller-retour) | Requête `/health` complète |
| ----------------------------- | -------------------------------- | -------------------------- |
| VM (réseau local de la salle) | 5 ms                             | 12 ms                      |
| Fargate (eu-north-1)          | 48 ms                            | 96 ms                      |

Locust réutilise ses connexions, donc chaque prédiction cloud paie environ un aller-retour, soit
à peu près 45 ms de réseau. Une fois ce réseau retiré, le temps côté serveur est plus faible sur
Fargate (p50 ≈ 10 à 15 ms) que sur la VM (p50 ≈ 60 ms), qui est une machine partagée. Le SLO
(p95 < 200 ms) est tenu dans les deux cas. Un client situé dans la même région que le service ne
paierait pas ces 45 ms.

## 2. Hypothèses

| Hypothèse                                   | Valeur                                                                                       | Source                                 |
| ------------------------------------------- | -------------------------------------------------------------------------------------------- | -------------------------------------- |
| Tâche Fargate                               | 0,5 vCPU / 1 Go, x86, 1 tâche                                                                | deploy/ecs/taskdef.json                |
| Prix Fargate eu-north-1 (x86, à la demande) | 0,0445 $/vCPU·h ; 0,0049 $/Go·h, soit 0,02715 $/h par tâche                                  | API AWS Pricing, 08/12/2026            |
| Heures allumées par mois                    | 730 (service toujours allumé, 24 h/24)                                                       | hypothèse de production                |
| Requêtes par mois (3 niveaux ci-dessous)    | 100 000 / 1 000 000 / 10 000 000                                                             | hypothèse : 1 M ≈ 0,4 req/s en moyenne |
| IPv4 publique                               | 0,005 $/h par tâche, soit 3,65 $/mois                                                        | API AWS Pricing (AmazonVPC)            |
| Stockage ECR                                | image ≈ 0,23 Go × 0,10 $/Go·mois ≈ 0,02 $                                                    | `aws ecr describe-images`              |
| Stockage S3                                 | modèle 0,7 Mo × 0,023 $/Go·mois, négligeable                                                 | `aws s3 ls`                            |
| Journaux CloudWatch                         | ≈ 100 octets par requête (une ligne d'accès uvicorn), ingestion 0,54 $/Go, rétention 7 jours | groupe /velov/b05                      |
| Transfert sortant                           | réponse < 1 ko, dans les 100 Go/mois gratuits d'AWS                                          | négligeable                            |

## 3. Estimation (AWS Pricing Calculator)

Lien public de l'estimation : `https://calculator.aws/#/estimate?id=36af069284d24004b33fe354b81e63df4fe928c5`
(le lien peut expirer : les totaux sont recopiés ci-dessous)

| Niveau de trafic | Requêtes / mois | Configuration                                                       | Coût mensuel |
| ---------------- | --------------- | ------------------------------------------------------------------- | ------------ |
| Faible           | 100 000         | 1 tâche, 730 h                                                      | ≈ 23,50 $    |
| Nominal          | 1 000 000       | 1 tâche, 730 h                                                      | ≈ 23,55 $    |
| Pic              | 10 000 000      | 2 tâches, 730 h (marge pour les pointes au-delà d'environ 20 req/s) | ≈ 47,50 $    |

Détail du niveau nominal : Fargate 19,82 $, IPv4 3,65 $, ECR 0,02 $, journaux 0,05 $, S3 ≈ 0 $.

Postes fixes, payés même sans trafic : la tâche Fargate tant qu'elle tourne (19,82 $/mois), l'IPv4
publique (3,65 $/mois, payée seulement quand une tâche tourne), le stockage ECR (≈ 0,02 $) et S3
(≈ 0 $). Pas d'ALB. Avec `desired-count 0` entre les séances, seuls ECR et S3 restent facturés, soit
quelques centimes par mois.

## 4. Ce qu'on en conclut

Coût pour 1 000 prédictions au niveau nominal : ≈ 0,024 $ (23,55 $ / 1 000 milliers de requêtes).
Le coût est presque entièrement fixe : à un million de requêtes, la tâche est occupée à environ 2 %.
Il ne baisse donc pas avec le trafic, et c'est l'argument principal des alternatives (Lambda, batch).
Décision et alternatives : voir `docs/adr/0004-deploiement-cloud.md`.
