# Quick Demo : RDS Multi-AZ - Mission DB007

*English version: [README.md](README.md)*

**Histoire :** l'agent **DB007**, consultant IT d'élite, est mandaté par **DataCorp**. Le CTO a une seule question : *« Si un data center tombe, combien de données perd-on, et combien de temps est-on à l'arrêt ? »* DB007 répond par une preuve en direct : une application écrit sans arrêt dans la base, il sabote la primaire, et les chiffres sortent du rapport de mission. **RPO** (données perdues) et **RTO** (temps d'arrêt), mesurés, pas promis.

**Format :** 50/50. CloudFormation et un script préparent tout avant le cours (base + poste de l'agent). En cours : la console RDS pour saboter, un shell Session Manager pour suivre l'agent.

## Trois versions, un seul agent

| | [01 - Multi-AZ DB instance](01-standby-multi-az/README.fr.md) | [02 - Multi-AZ DB cluster](02-multi-az-db-cluster/README.fr.md) | [03 - Aurora PostgreSQL](03-aurora-postgresql/README.fr.md) |
|---|---|---|---|
| Topologie | 1 primaire + 1 **standby**, 2 AZ | 1 writer + 2 **standbys lisibles**, 3 AZ | 1 writer + 1 reader ; **stockage partagé**, 6 copies sur 3 AZ |
| D'où vient la durabilité | réplication synchrone vers la standby | semi-synchrone : un commit attend au moins un reader | quorum de stockage : un commit attend 4 copies sur 6 |
| Standby utilisable en lecture | non (pas d'endpoint) | oui (reader endpoint) | oui (reader endpoint) |
| Bascule typique (AWS) | 60 à 120 secondes | moins de 35 secondes | une trentaine de secondes ou moins |
| RPO | 0 | 0 | 0 |
| Bascule dans la console | Actions > Reboot > **Reboot with failover** | Actions > **Failover** | Actions > **Failover** |
| Classes d'instance (ici) | toutes (`db.t4g.micro`) | seulement les classes à NVMe local (`db.c6gd.medium`) | classes Aurora (`db.t4g.medium`) |
| Temps de création | environ 15 minutes | environ 20 à 25 minutes | environ 15 à 20 minutes |
| Durée de la démo | environ 12 minutes | environ 12 minutes | environ 12 minutes |

Chaque version est **indépendante** : sa pile, sa base, son agent, ses security groups. Montrez-en une, deux ou trois, y compris la **course** ci-dessous. Elles partagent un même réseau, [00-vpc-features-bootstrap](00-vpc-features-bootstrap/README.fr.md) : un seul VPC au lieu de trois, pour que les trois tiennent dans la même Région sans buter sur le quota de VPC.

> En production, les standbys lisibles de 02 et les readers de 03 sont un bonus en plus de la haute disponibilité (passage à l'échelle des lectures). Cette démo se concentre sur ce que les trois partagent : survivre à la perte de la primaire.

**Et ensuite : [04 - Chaos engineering avec AWS FIS](04-chaos-engineering-with-aws-fis/README.fr.md).** Les mêmes bascules, sous forme de modèles d'expérience AWS FIS : un par version (deux pour la 02 : l'action native et un runbook Automation), plus la course en un clic. Reproductible, journalisé, audité. Sa propre stack, par-dessus les versions déployées.

## Fichiers

| Fichier | Rôle |
|---|---|
| [agent/db007_agent.py](agent/db007_agent.py) | L'agent DB007, commun à toutes les versions : `db007 status`, `run` (`--load` pour une charge d'écriture en arrière-plan), `failover`, `events`, `lag` |
| [00-vpc-features-bootstrap/](00-vpc-features-bootstrap/) | Le réseau partagé (VPC, subnets), exporté vers les versions |
| [01-standby-multi-az/](01-standby-multi-az/) | Template + README (EN/FR) de la version 01 |
| [02-multi-az-db-cluster/](02-multi-az-db-cluster/) | Template + README (EN/FR) de la version 02 |
| [03-aurora-postgresql/](03-aurora-postgresql/) | Template + README (EN/FR) de la version 03 |
| [04-chaos-engineering-with-aws-fis/](04-chaos-engineering-with-aws-fis/) | Template (expériences FIS, sa propre stack `quick-demo-rds-04-fis`) + README (EN/FR) de la version 04 |
| [scripts/deploy.sh](scripts/deploy.sh) / [.ps1](scripts/deploy.ps1) | `--version` obligatoire : `00` (le réseau partagé seul), ou le réseau partagé puis `01`, `02`, `03`, `both` (01+02) ou `all`, en parallèle. Injecte l'agent dans les templates |
| [scripts/cleanup.sh](scripts/cleanup.sh) / [.ps1](scripts/cleanup.ps1) | `--version` obligatoire, mêmes choix : supprime les versions, puis le réseau partagé quand plus aucune version ne l'utilise |
| [RELATED-DEMO-IDEAS.fr.md](RELATED-DEMO-IDEAS.fr.md) | Future version 05 (Aurora Global Database) et démos connexes (RDS Proxy, read replicas, FIS...) |

## Ce que l'agent prouve (et comment)

- **Le RPO, prouvé :** l'agent garde la liste de toutes les écritures dont le COMMIT a été **confirmé**. Après la bascule, il vérifie que chacune est en base. Les écritures coupées pendant la panne, jamais confirmées, sont comptées à part : ce n'est pas une perte de données, puisque l'application n'a jamais reçu de confirmation.
- **Le RTO, mesuré :** de la première écriture échouée à la première écriture confirmée, avec une nouvelle tentative fixe toutes les 0,5 s (précision : environ 2 à 3 secondes : 2 s pour se connecter, 3 s pour qu'une écriture réponde). Une écriture sans réponse au bout de 3 s est abandonnée et comptée *in doubt* : sans ce délai, un COMMIT bloqué sur l'ancien writer retient le client longtemps après le retour de la base (90 s au lieu de 16 s, vu sur la version 02).
- **Le mécanisme, montré :** chaque seconde, l'agent résout l'endpoint. On voit le nom DNS rester le même pendant que son IP passe dans une autre AZ : c'est ainsi que tous les clients suivent la bascule sans changer leur configuration.
- **La lecture après écriture, mesurée (`db007 lag`, versions 02 et 03) :** le temps avant qu'une écriture commitée devienne lisible sur chaque reader, mesuré avec la seule horloge de l'agent, plus la part des lectures immédiates qui l'ont manquée. *Durable n'est pas lisible.*
- **Aucun mot de passe nulle part :** RDS génère le mot de passe et le garde dans Secrets Manager (`ManageMasterUserPassword`). L'agent le lit avec le rôle de son instance.

L'agent ouvre une nouvelle connexion pour chaque écriture, comme un client bien élevé : il ne garde jamais une connexion morte ni une réponse DNS périmée. Les applications avec des pools de connexions longues se comportent autrement : voir [RDS Proxy dans les idées connexes](RELATED-DEMO-IDEAS.fr.md#1-rds-proxy-sa-propre-démo).

## Avant le cours (30 min avant)

```bash
./scripts/deploy.sh --version 01 --profile main --region eu-west-1      # ou 00, 02, 03, both, all
```
```powershell
.\scripts\deploy.ps1 -Version 01 -AwsProfile main -Region eu-west-1
```
Le script crée d'abord le réseau partagé (pile `quick-demo-rds-00-vpc`, environ 1 minute la première fois, rien à faire ensuite), puis les versions. `--version` n'a pas de valeur par défaut : sans lui, le script affiche seulement son mode d'emploi. `--version 00` crée le réseau partagé seul, à l'avance. À la fin, il affiche le **SessionManagerUrl** de chaque agent et le **DatabaseConsoleUrl**. Ouvrez-les avant le cours. L'agent finit de s'installer environ 2 minutes après la pile.

## La course (+3 min)

Le final qui rend les différences visibles. Avec `--version all` : une course à trois. Avec `--version both` : 01 contre 02.

1. Un onglet Session Manager par agent, côte à côte (01, 02, 03). Dans chacun : `db007 run --load`, puis laissez tourner **2 minutes** (voir plus bas).
2. Un onglet console RDS par base, boîte de dialogue ouverte : *Reboot with failover* pour 01, *Failover* pour 02 et 03. Ou un shell de plus par agent avec `db007 failover` prêt à taper. Ou bien, en un clic, l'expérience de course de la [version 04 (AWS FIS)](04-chaos-engineering-with-aws-fis/README.fr.md#la-course-3-min).
3. Confirmer tout **en même temps**.
4. Observer l'arrivée des lignes `BACK`.
5. `Ctrl+C` partout : trois rapports de mission, le même RPO (0), trois RTO.

**Au repos ou sous charge ?** Mesuré sur de petites bases **au repos** (eu-west-1, décembre 2026) : 03 revient en environ **2,5 s**, 01 et 02 tous les deux en environ **17 à 21 s**. Sans rien à récupérer, il reste pour 01 et 02 la même partie fixe : la détection de la panne, puis la mise à jour du DNS. Les chiffres d'AWS (01 : 60 à 120 s, 02 : moins de 35 s) supposent une **vraie charge** : plus il y a de données non écrites et de WAL, plus 01 met de temps à récupérer avant d'ouvrir. C'est le rôle de `--load` : 2 workers en arrière-plan écrivent sans arrêt des transactions d'environ 2 Mo (table `db007_ballast`, plafonnée à ~100 Mo), sur leurs propres connexions, et les lignes `UP` affichent leur débit. Laissez tourner 2 minutes pour que les pages modifiées et le WAL s'accumulent avant la bascule. **L'effet sous charge reste à mesurer en répétition** : notez vos chiffres au repos et sous charge, côte à côte.

> Charge et précision : si des lignes `DOWN ... no answer after 3s` apparaissent **avant** la bascule, la base est saturée : utilisez `--load 1`. Sur Aurora (03), les écritures massives sont facturées en I/O : quelques minutes coûtent quelques centimes, pas plus.

> **Version 02, une bascule à la fois :** après une bascule, l'ancien writer est reconstruit en reader (événement *Recovery of the DB instance has started*, puis *... is complete*) : environ **10 à 15 minutes**. Une nouvelle bascule demandée pendant ce temps est **acceptée, puis différée** jusqu'à ce que le cluster soit de nouveau sain (vu en répétition : demandée à 12:35, faite à 12:42). Avant un nouvel essai, `db007 events` doit afficher *Recovery of the DB instance is complete*. Les expériences de la [version 04](04-chaos-engineering-with-aws-fis/README.fr.md#une-expérience-en-trois-actes) le vérifient pour vous, et refusent de basculer d'ici là.

> 💬 *Même promesse sur les données (RPO 0), trois architectures. 01 : la standby doit démarrer en tant que primaire. 02 : les standbys sont des instances PostgreSQL déjà démarrées qui rejouent les changements. 03 : il n'y a même rien à rejouer, le nouveau writer se branche sur le même stockage partagé.*

> 💬 *Pourquoi 01 et 02 se ressemblent-ils sur une base au repos ? Parce que ce qui reste dans les deux cas, c'est surtout la détection de la panne et la mise à jour DNS de l'endpoint. Sous charge, 01 a davantage à récupérer. Et Aurora va encore plus vite quand le client cesse d'attendre le DNS : RDS Proxy ou les pilotes AWS Advanced Wrapper ([idées connexes](RELATED-DEMO-IDEAS.fr.md#2-aurora-encore-plus-rapide-avec-rds-proxy-ou-les-pilotes-aws-advanced-wrapper)).*

Notez les RTO au tableau : ce sont **vos** chiffres, mesurés devant la salle. Si un essai vous surprend, c'est aussi un moment pédagogique : un temps de bascule est une distribution, pas une constante.

### La course à la lecture (02 et 03, +3 min)
Même idée pour les readers : `db007 lag` dans l'agent de 02 et dans celui de 03, côte à côte, pendant une minute. Deux architectures, deux profils de lecture après écriture. Et une passerelle vers la future [version 05](RELATED-DEMO-IDEAS.fr.md#future-version-05--aurora-global-database-pour-le-module-rtorpo) : la même mesure, entre deux Régions.

## Dépannage (toutes les versions)

| Symptôme | Cause / correction |
|---|---|
| `db007: command not found` | L'agent est encore en cours d'installation (2 min après la pile). Log : `sudo tail /var/log/cloud-init-output.log` |
| `db007: command not found`, et le log affiche `Killed` juste après `dnf install` | Mémoire insuffisante : `dnf` a besoin de plus que le 1 Go d'un `t3.micro` (les templates utilisent un `t3.small`). Le user data ne s'exécute qu'une fois : réparer à la main (ajouter du swap, puis `sudo bash /var/lib/cloud/instance/scripts/part-001`) ou supprimer et redéployer la version |
| Session Manager : *not connected* | L'agent SSM ne s'est pas encore enregistré : attendre 1 minute |
| `db007 run` : *password authentication failed* au démarrage | Rare : le secret géré était en cours de rotation. Relancer |
| La pile échoue sur la base | Classe d'instance non proposée dans la Région ou l'AZ (voir le README de chaque version), ou quota atteint |
| Une version échoue : *No export named quick-demo-rds-00-vpc-...* | Le réseau partagé manque : déployer avec le script, qui le crée d'abord |
| La suppression de `quick-demo-rds-00-vpc` échoue : *Export ... is in use* | Une version l'importe encore : supprimer d'abord les versions ([pourquoi](00-vpc-features-bootstrap/README.fr.md#le-piège--les-exports-lient-les-piles)) |
| Le script de déploiement échoue sur la taille du template | L'agent a trop grossi : le template rendu doit rester sous 51 200 octets |

## Coût et nettoyage

- Version 01 : un `db.t4g.micro` en Multi-AZ (facturé deux fois) + 20 Go gp3 + un `t3.small` (le poste de l'agent) : quelques centimes de l'heure.
- Version 02 : **trois** `db.c6gd.medium` + stockage io1 (100 Go, 1000 IOPS) : la plus chère, comptez quelques dizaines de centimes de l'heure.
- Version 03 : **deux** `db.t4g.medium` Aurora + stockage et I/O (minimes ici).

Vérifiez dans l'AWS Pricing Calculator pour votre Région, déployez juste avant la démo, supprimez juste après.

```bash
./scripts/cleanup.sh --version all --profile main --region eu-west-1
```
```powershell
.\scripts\cleanup.ps1 -Version all -AwsProfile main -Region eu-west-1
```
Aucun snapshot final n'est conservé (`DeletionPolicy: Delete`). Le réseau partagé part en dernier, et seulement quand plus aucune version n'existe : `--version 01` le garde si 02 ou 03 tournent encore. Suppression à la main dans la console ? Même ordre : les versions, puis `quick-demo-rds-00-vpc`. Les scripts ne touchent pas à la stack FIS de la version 04 (`quick-demo-rds-04-fis`) : [supprimez-la à part](04-chaos-engineering-with-aws-fis/README.fr.md#coût-et-nettoyage).
