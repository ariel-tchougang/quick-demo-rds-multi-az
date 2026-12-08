# Version 02 : Multi-AZ DB cluster (writer + 2 standbys lisibles)

*English version: [README.md](README.md) - Vue d'ensemble et la course : [../README.fr.md](../README.fr.md)*

**Durée :** environ 12 minutes. **Topologie :** une instance writer et deux instances reader, chacune dans sa propre AZ (3 AZ). La réplication est **semi-synchrone** : un commit n'est confirmé qu'une fois qu'au moins un reader l'a reçu. L'objectif ici : comparer la **vitesse de bascule** avec la version 01.

## Avant le cours

```bash
./scripts/deploy.sh --version 02 --profile main --region eu-west-1
```
```powershell
.\scripts\deploy.ps1 -Version 02 -AwsProfile main -Region eu-west-1
```
Environ 20 à 25 minutes (plus environ 1 minute la première fois : le script crée d'abord le [réseau partagé](../00-vpc-features-bootstrap/README.fr.md)). Ouvrir les deux liens affichés à la fin : **SessionManagerUrl** (shell de l'agent) et **DatabaseConsoleUrl** (le DB cluster dans la console RDS).

Classe d'instance : les Multi-AZ DB clusters n'acceptent que certaines classes (avec stockage NVMe local, le « d »). Vérifier la Région avant le cours :
```bash
aws rds describe-orderable-db-instance-options --engine postgres --db-instance-class db.c6gd.medium \
  --query "OrderableDBInstanceOptions[?SupportsClusters].[EngineVersion,AvailabilityZones[].Name]" --output text
```
Si rien ne revient, déployer avec une autre classe (paramètre `DBClusterInstanceClass` du template).

## La démo (~12 min)

### 1. Briefing de mission (1 min)
Console RDS > `quick-demo-db007-cluster` : **trois instances**, un **Writer** et deux **Readers**, dans trois AZ différentes. Onglet **Connectivity & security** : un **writer endpoint** et un **reader endpoint**.
> 💬 *Ici les standbys ne dorment pas : ce sont des instances PostgreSQL déjà démarrées, qui rejouent chaque changement et peuvent même servir des lectures. Un commit attend au moins l'une d'elles : RPO = 0 là aussi.*

### 2. Reconnaissance (1 min)
```bash
db007 status
```
`WRITER` dans une AZ, deux `reader` dans les deux autres. Le writer endpoint se résout vers une IP de l'AZ du writer.

### 3. Activité normale (1 min)
```bash
db007 run
```

### 4. Sabotage contrôlé (1 min)
Console RDS > sélectionner le **DB cluster** (pas une instance) > **Actions** > **Failover** > **Confirm**.

### 5. Zone de turbulences, plus courte (moins d'une minute)
`DOWN`, puis la ligne `DNS` : le writer endpoint pointe maintenant vers l'ancien reader.

### 6. Reprise
`BACK ... writes resumed after XX s - new primary ...` : typiquement **moins de 35 secondes**.
> 💬 *Pourquoi plus rapide ? Pas de reprise après crash : le reader promu tournait déjà et était à jour. Ce qui reste, c'est surtout la mise à jour DNS de l'endpoint.*

> **Retour du terrain : le client compte aussi.** En répétition, une écriture envoyée à l'ancien writer juste avant la bascule est restée bloquée au COMMIT : en réplication semi-synchrone, le COMMIT attend un reader, et ce reader était justement en train d'être promu. Le DNS avait basculé après 16 s, mais le client a attendu 90 s, jusqu'à ce que l'ancien writer ferme la connexion. `statement_timeout` ne couvre pas cette attente. L'agent abandonne maintenant une écriture après 3 s (la ligne `no answer after 3s, connection abandoned`), et la compte *in doubt*.
> 💬 *La base était revenue après 16 secondes. Une application sans timeout côté client serait restée en panne 90 secondes. Le RTO s'écrit aussi dans la configuration de votre client.*

### 7. La preuve (2 min)
`Ctrl+C` : même rapport de mission qu'en version 01, même **RPO = 0**, un **RTO** plus court. Même nuance sur les *writes in doubt*.

### 8. La chronologie officielle d'AWS (1 min)
```bash
db007 events
```
Ou la console : **Logs & events**. Les événements du cluster (failover started, completed) et ceux des instances.

### 9. Le nouvel ordre (30 s)
```bash
db007 status
```
Un ancien reader est maintenant le `WRITER`. L'ancien writer est devenu reader.

### 10. Bonus : en combien de temps les readers voient-ils une écriture ? (3 min)
```bash
db007 lag
```
Une écriture par seconde sur le writer. Pour chaque reader, l'agent affiche le temps avant que la ligne commitée y devienne **lisible**, et si une lecture lancée **immédiatement** après le COMMIT l'a manquée (`stale`). `Ctrl+C` : médiane, p95 et maximum par reader.

Comment il mesure : une seule horloge, celle de l'agent. Il écrit sur le writer, puis interroge chaque reader par **son propre endpoint d'instance** (le reader endpoint en choisirait un au hasard) jusqu'à voir la ligne. Aucune comparaison entre les horloges de deux serveurs.

> **L'effet recherché :** *durable n'est pas lisible.* La réplication semi-synchrone garantit qu'au moins un reader a **reçu** le changement avant le retour du COMMIT, pas qu'il l'a déjà **rejoué**, ce qui le rend lisible.
> 💬 *Attendez-vous à quelques millisecondes (à mesurer en répétition). C'est infime, mais ce n'est pas zéro : une application qui doit relire ce qu'elle vient d'écrire le lit **sur le writer endpoint**. Les readers servent les lectures qui tolèrent quelques millisecondes de retard : tableaux de bord, recherches, rapports.*

Comparer avec le chiffre d'AWS : console RDS > une instance reader > **Monitoring** > `ReplicaLag`.

## Checklist de répétition

- [ ] La classe d'instance est proposée dans votre Région (commande ci-dessus), et la pile se crée sans erreur.
- [ ] Stockage : le template utilise io1 (100 Go, 1000 IOPS), la configuration documentée et sûre. Pour réduire le coût, essayer gp3 en répétition (par exemple `StorageType=gp3 AllocatedStorage=400 Iops=12000`).
- [ ] La console propose **Actions > Failover** sur le cluster.
- [ ] Votre RTO, à comparer avec la version 01.
- [ ] `db007 lag` : vos chiffres de lecture après écriture, à comparer avec la version 03.

## Dépannage

| Symptôme | Cause / correction |
|---|---|
| La pile échoue : classe d'instance non supportée | Choisir une classe renvoyée par la commande ci-dessus (paramètre `DBClusterInstanceClass`) |
| La pile échoue : stockage ou IOPS | Garder les valeurs par défaut (io1 / 100 / 1000) |
| *Failover* n'est pas dans le menu Actions | Vous avez sélectionné une instance : sélectionner la ligne du DB cluster |

Problèmes communs et nettoyage : [../README.fr.md](../README.fr.md#dépannage-toutes-les-versions).
