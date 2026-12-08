# Version 04 : chaos engineering avec AWS FIS

*English version: [README.md](README.md) - Vue d'ensemble et les versions : [../README.fr.md](../README.fr.md)*

**Histoire :** le CTO de DataCorp a vu la bascule. Maintenant, c'est l'équipe conformité qui pose une question : *« D'accord, vous avez cliqué sur un bouton une fois. Pouvez-vous refaire le même test chaque mois, de la même façon, avec une trace d'audit ? »* DB007 transforme la bascule en **expérience** : un modèle AWS Fault Injection Service (FIS), versionné dans CloudFormation, lancé en un clic, journalisé et visible dans CloudTrail.

**Format :** 50/50. CloudFormation crée les modèles d'expérience avant le cours. En cours : la console FIS pour les lancer, le shell de l'agent pour mesurer. [L'annexe](#annexe--construire-un-modèle-à-la-main-dans-la-console) montre comment construire un modèle à la main, en direct, dans la console.

**Durée :** environ 12 minutes pour une version, +3 minutes pour la course. **Prérequis :** la ou les versions ciblées, déployées comme d'habitude (01, 02, 03 ou `all`).

## Une expérience en trois actes

Chaque modèle suit la forme classique d'une expérience de chaos : **vérifier l'état stable, injecter la panne, vérifier le résultat.** Trois actions à la suite (*Start after*) :

| Action | Ce qu'elle fait | Durée |
|---|---|---|
| `CheckXX` | Runbook `PreFailoverCheck` : la base est-elle prête à basculer ? Disponible, Multi-AZ, et aucune instance encore en reconstruction après une bascule précédente. Note le writer (01 : l'AZ de la primaire) dans Parameter Store. **Pas prête : l'expérience s'arrête là, avant toute bascule.** | quelques secondes |
| `FailoverXX` | La bascule elle-même. Une action FIS native fait **un appel d'API** et se termine dès que RDS **accepte** la demande | quelques secondes |
| `WaitXX` | Runbook `PostFailoverWait` : attend que le writer (01 : l'AZ) soit **différent** de celui noté par `CheckXX`, et que la base soit de nouveau disponible. Jusqu'à 27 minutes | la vraie bascule |

**Pourquoi trois actes ?** Sans `WaitXX`, l'expérience indique `Completed` quand RDS a seulement *accepté* la demande : vu en répétition, une expérience `Completed` à 12:35 pour une bascule faite à 12:42. Sans `CheckXX`, rien ne dit *pourquoi* RDS a attendu (l'ancien writer était encore en reconstruction). Les actions FIS ne peuvent pas se passer de données : **Parameter Store** (`/db007/fis/0X/before`) leur sert de mémoire partagée.

## Ce que la stack crée

| Modèle d'expérience (tag `Name`) | L'action `FailoverXX` | Cible |
|---|---|---|
| `DB007-01-reboot-with-failover` | `aws:rds:reboot-db-instances`, `forceFailover = true` | l'instance `quick-demo-db007-standby` |
| `DB007-02-native-failover` | `aws:rds:failover-db-cluster` | le Multi-AZ DB cluster `quick-demo-db007-cluster` |
| `DB007-02-ssm-failover` | `aws:ssm:start-automation-execution`, runbook `Failover` | le même cluster, via l'API RDS |
| `DB007-03-aurora-failover` | `aws:rds:failover-db-cluster` | le cluster Aurora `quick-demo-db007-aurora` |
| `DB007-race-02-native` (ou `-ssm`) | les trois bascules ci-dessus, **dans la même seconde** | les trois bases |

En plus :
- trois **runbooks** (Systems Manager Automation) : `PreFailoverCheck`, `PostFailoverWait`, et `Failover` pour `02-ssm` ;
- leur **rôle** : lire les bases, basculer `quick-demo-db007-cluster` uniquement, lire et écrire `/db007/fis/*` ;
- le **rôle d'expérience**, endossé par FIS : politique gérée AWS `AWSFaultInjectionSimulatorRDSAccess`, plus le lancement des runbooks et la livraison des logs ;
- trois **paramètres** `/db007/fis/01/before`, `02`, `03` ;
- le log group `/aws/fis/quick-demo-db007` (7 jours).

La stack est **indépendante** : elle n'importe rien et désigne ses cibles par ARN (les identifiants de 01, 02 et 03 sont fixes). Créez-la avant ou après les versions. Un modèle dont la base n'existe pas échoue à sa première action, rien d'autre ne casse.

> **Pourquoi deux modèles pour la 02 ?** La documentation décrit `aws:rds:failover-db-cluster` pour les clusters **Aurora**. La version 02 est un **Multi-AZ DB cluster** (RDS for PostgreSQL, pas Aurora). **Testé dans eu-west-1 (décembre 2026) : l'action native fonctionne aussi dessus.** L'expérience `02-ssm` reste là comme plan B, et comme leçon : FIS lance un runbook Systems Manager Automation qui appelle l'API RDS `FailoverDBCluster`. C'est ainsi qu'on étend FIS à n'importe quelle API pour laquelle il n'a pas d'action.

## Avant le cours

D'abord la ou les versions (15 à 25 minutes), comme d'habitude :
```bash
./scripts/deploy.sh --version 01 --profile main --region eu-west-1      # ou 02, 03, all
```
Puis la stack FIS (environ 1 minute) :
```bash
aws cloudformation deploy --template-file 04-chaos-engineering-with-aws-fis/template.yaml \
  --stack-name quick-demo-rds-04-fis --capabilities CAPABILITY_IAM --profile main --region eu-west-1
aws cloudformation describe-stacks --stack-name quick-demo-rds-04-fis --profile main --region eu-west-1 \
  --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" --output text
```
```powershell
aws cloudformation deploy --template-file 04-chaos-engineering-with-aws-fis/template.yaml --stack-name quick-demo-rds-04-fis --capabilities CAPABILITY_IAM --profile main --region eu-west-1
aws cloudformation describe-stacks --stack-name quick-demo-rds-04-fis --profile main --region eu-west-1 --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" --output text
```
Les sorties donnent une commande `aws fis start-experiment` toute prête par modèle (`Start01`, `Start02Native`, `Start02Ssm`, `Start03`, `StartRace`), si vous préférez la ligne de commande à la console.

## La démo (~12 min, une version)

L'exemple utilise la version 01. Pour 02 et 03, seul le modèle change ([tableau ci-dessus](#ce-que-la-stack-crée)).

### 1. Briefing : l'expérience, lue à voix haute (2 min)
Console FIS > **Experiment templates** > `DB007-01-reboot-with-failover`. Parcourez les onglets :
- **Actions :** `Check01`, puis `Failover01` (*Start after* `Check01`), puis `Wait01` (*Start after* `Failover01`). La bascule est `aws:rds:reboot-db-instances` avec `forceFailover = true` : exactement le *Reboot with failover* de la console, mis par écrit.
- **Targets :** l'ARN de `quick-demo-db007-standby`, type de ressource `aws:rds:db`.
- **Service access :** le rôle d'expérience. FIS agit **avec ce rôle**, pas avec votre identité.
- **Stop conditions :** aucune (pourquoi : voir plus bas).
- **Logs :** le log group `/aws/fis/quick-demo-db007`.

> 💬 *La dernière fois, j'ai cassé le primaire d'un clic. Un clic, ça ne se relit pas, ça ne se rejoue pas à l'identique, ça ne se planifie pas. Ce modèle, c'est du code : il est dans Git, il passe en revue, et il s'exécute pareil à chaque fois. Et il vérifie avant de casser, puis vérifie que c'est vraiment cassé.*

### 2. Activité normale (1 min)
Dans l'agent (SessionManagerUrl de la version) :
```bash
db007 run
```

### 3. Sabotage contrôlé, par l'expérience (30 s)
Console FIS > le modèle > **Start experiment** > confirmez. Ou bien la commande `Start01` des sorties, dans CloudShell.

Dans l'expérience, onglet **Actions** : `Check01` se termine en quelques secondes, `Failover01` aussi (demande acceptée), puis `Wait01` reste `Running` pendant que RDS fait le travail.

### 4. Turbulences et reprise
Même spectacle qu'avec le clic manuel : `DOWN`, la ligne `DNS`, puis `BACK ... writes resumed after XX s`. Quelques secondes plus tard, `Wait01` se termine, puis l'expérience : `Completed` veut maintenant dire **bascule faite**.
> 💬 *La base ne sait pas qui a appuyé sur la détente. La bascule est la même, donc le RTO est le même que lors de vos essais manuels.*

### 5. La preuve (2 min)
`Ctrl+C` : le rapport de mission, RPO = 0 et le RTO. Puis `db007 events` : les mêmes événements RDS qu'une bascule manuelle.

### 6. La trace d'audit (2 min), ce que le clic ne vous donnait pas
- **Console FIS > Experiments** > votre expérience, onglet **Timeline** : trois barres à la suite, une vérification courte, une demande courte, une longue attente.
- **Systems Manager > Automation** : les exécutions de `PreFailoverCheck` et `PostFailoverWait`, avec ce qu'elles ont trouvé (sortie `Before`, puis `Before` / `After`).
- **CloudWatch > Log groups > `/aws/fis/quick-demo-db007`** : l'expérience en enregistrements JSON (début, cible résolue, début et fin de chaque action).
- **CloudTrail > Event history**, nom d'événement `RebootDBInstance` (ou `FailoverDBCluster`) : l'appelant est le **rôle d'expérience**, pas une personne.

> 💬 *Trois réponses pour l'auditeur : qui (le rôle, lancé par qui), quoi (le modèle, versionné), quand (les logs). C'est la différence entre casser quelque chose et mener une expérience.*

## Version 02 : l'action native, puis le runbook

1. Dans l'agent de la 02 : `db007 run`. Lancez **`DB007-02-native-failover`** : `Completed`, et une ligne `BACK` dans l'agent. L'action native fonctionne sur un Multi-AZ DB cluster, même si la documentation ne cite qu'Aurora.
2. **Relancez-la tout de suite** : `Check02` **échoue** en quelques secondes, avec un message du type *quick-demo-db007-cluster-instance-3 is still recovering from the previous failover*. Aucune bascule n'a été demandée.
   - Après une bascule, RDS reconstruit l'ancien writer en reader pendant environ **10 à 15 minutes** (`db007 events` : *Recovery of the DB instance has started*, puis *... is complete*). Une bascule demandée pendant ce temps est acceptée, puis **différée** jusqu'à ce que le cluster soit de nouveau sain : vu en répétition, demandée à 12:35, faite à 12:42. `Check02` la refuse à la place, avec la raison.
   > 💬 *Une bonne expérience ne casse pas un système déjà en train de se réparer : elle mesurerait la réparation, pas la bascule.*
3. Une fois que `db007 events` affiche *Recovery of the DB instance is complete*, lancez **`DB007-02-ssm-failover`** (la bascule repart dans l'autre sens). L'action du milieu est maintenant un runbook qui appelle l'API RDS `FailoverDBCluster` : montrez-le dans **Systems Manager > Automation**.

> 💬 *FIS n'a pas une action pour tout. Un runbook l'étend à n'importe quelle API AWS : si vous savez le scripter, vous savez l'injecter. Ici, la vérification et l'observateur sont aussi des runbooks.*

## La course (+3 min)

Nécessite `--version all` (les trois bases) et la stack FIS.

1. Un onglet Session Manager par agent (01, 02, 03), côte à côte. Dans chacun : `db007 run`.
2. Lancez **`DB007-race-02-native`** (ou `-ssm`). Les trois vérifications tournent ensemble ; **chaque bascule attend les trois vérifications**, donc les trois bascules partent **dans la même seconde**. Si une base n'est pas prête, la course ne part pas du tout : un départ équitable ou pas de départ.
3. Regardez arriver les lignes `BACK`, puis `Ctrl+C` partout : trois rapports, trois RTO.
4. La **Timeline** de l'expérience : les trois barres `WaitXX` se terminent à des moments différents. Le résultat de la course est aussi écrit dans l'expérience.

Le modèle de course utilise la méthode 02 du paramètre `Race02Method` : `native` par défaut, `ssm` pour faire la course avec le runbook (`--parameter-overrides Race02Method=ssm` au déploiement de la stack).

## Pourquoi pas de condition d'arrêt ?

Une condition d'arrêt (stop condition) est une alarme CloudWatch surveillée **pendant** l'expérience : si elle se déclenche, FIS arrête les actions encore en cours. Ici, la panne est un seul appel d'API, et une bascule ne s'arrête pas à mi-chemin : il n'y a rien à arrêter. Le garde-fou de cette expérience se trouve **avant** la panne : l'action `CheckXX`.

Les conditions d'arrêt comptent pour les pannes **longues** :
- un stress CPU de 10 minutes ;
- une perturbation réseau ;
- une série de bascules séparées par `aws:fis:wait`.

C'est là que se place le garde-fou classique : *« arrête si le taux d'erreur de l'application dépasse X »*.

> 💬 *En production, la question n'est pas « est-ce que je peux le casser ? » mais « comment j'arrête à temps si ça se passe plus mal que prévu ? ». La vérification, c'est le contrôle technique ; la condition d'arrêt, c'est le frein d'urgence.*

## Checklist de répétition

- [ ] La stack FIS se déploie, et les sorties affichent les 5 commandes.
- [ ] `01` : trois actions `Completed`, et votre RTO correspond à vos essais manuels.
- [ ] `02-native` : `Completed`. Relancée tout de suite : `Check02` échoue avec le message *still recovering*.
- [ ] `02-ssm`, une fois la reconstruction terminée : `Completed`.
- [ ] `03` : `Completed`.
- [ ] Systems Manager > Automation : les sorties `Before` / `After` des runbooks.
- [ ] Le log group `/aws/fis/quick-demo-db007` reçoit les enregistrements de chaque expérience.
- [ ] CloudTrail : retrouvez l'événement de bascule et son appelant (comptez quelques minutes avant qu'il apparaisse).
- [ ] La course, avec les trois bases prêtes.

## Dépannage

| Symptôme | Cause / solution |
|---|---|
| `CheckXX` échoue : *still recovering from the previous failover* | Normal juste après une bascule (surtout sur la 02) : attendez *Recovery of the DB instance is complete* dans `db007 events`, environ 10 à 15 minutes |
| `CheckXX` échoue : *... is not available* / *wait until every instance is available* | La base est occupée (bascule, reboot, modification en cours) : attendez, puis relancez |
| L'expérience échoue à `Failover01` ou `Failover03` : *target resolution* / aucune cible trouvée | La version ciblée n'est pas déployée (ou est en cours de suppression). La course a besoin des trois |
| `WaitXX` échoue : *no failover seen* (après 27 minutes) | RDS n'a jamais exécuté la bascule : regardez `db007 events` et la console RDS. Le writer noté avant est dans Parameter Store (`/db007/fis/0X/before`) |
| `02-native` échoue | L'action n'est documentée que pour Aurora, et a fonctionné sur la 02 en décembre 2026. Si AWS change cela : utilisez `02-ssm`, et `Race02Method=ssm` |
| Une action runbook échoue : *AccessDenied* | Les rôles de la stack ont été modifiés : redéployez la stack. Le détail est dans l'exécution Automation (Systems Manager > Automation) |
| Aucun enregistrement dans le log group | La livraison des logs prend un moment : attendez 1 minute. Toujours rien ? Vérifiez l'instruction `DeliverExperimentLogs` du rôle d'expérience |
| *Start experiment* est refusé (permissions) | Votre propre identité a besoin de `fis:StartExperiment` et de `iam:PassRole` sur le rôle d'expérience |

## Coût et nettoyage

FIS facture **à la minute d'action** (voir la page de tarification AWS FIS pour votre Région) : l'action `WaitXX` dure aussi longtemps que la bascule, donc quelques centimes par expérience. Les étapes des runbooks restent dans l'offre gratuite de Systems Manager Automation pour cet usage. Les modèles, rôles, runbooks et paramètres ne coûtent rien tant qu'ils ne servent pas.

Les scripts de nettoyage des versions ne touchent pas à cette stack. Supprimez-la à part :
```bash
aws cloudformation delete-stack --stack-name quick-demo-rds-04-fis --profile main --region eu-west-1
```
Le log group et les paramètres partent avec elle. Les expériences déjà lancées restent listées dans la console FIS (historique), sans coût.

## Annexe : construire un modèle à la main dans la console

Pour montrer en direct comment un modèle se construit, commencez par la **bascule seule**, puis ajoutez la vérification et l'observateur. La stack a déjà créé les rôles, les runbooks, les paramètres et le log group : réutilisez-les (voir les sorties de la stack).

Console FIS > **Experiment templates** > **Create experiment template** :

1. **Template details :** une description (par ex. *DB007 01 à la main*) et un nom. Account targeting : ce compte.
2. **Actions and targets :**
   - **Add action :** un nom (lettres, chiffres, tirets, underscores, par ex. `Failover01`), le **type d'action**, ses **paramètres**, *Start after* si besoin, puis **Save**. Pour une action RDS, FIS crée une cible pour elle.
   - **Modifier la cible :** type de ressource, méthode **Resource IDs**, puis choisir la base. Mode de sélection : toutes. **Save**.
   - Experiment options : empty target resolution mode **Fail**.
3. **Service access :** **Use an existing IAM role** > le `ExperimentRoleArn` de la stack.
4. **Optional settings :** stop conditions : aucune. **Logs :** CloudWatch Logs > `/aws/fis/quick-demo-db007`. Tags : `Name` = un nom pour le retrouver dans la liste.
5. **Review and create :** confirmez.

L'action de bascule, par modèle :

| Modèle | Type d'action | Paramètres | Cible (type de ressource > ressource) |
|---|---|---|---|
| 01 | `aws:rds:reboot-db-instances` | `forceFailover` = `true` | `aws:rds:db` > `quick-demo-db007-standby` |
| 02 native | `aws:rds:failover-db-cluster` | aucun | `aws:rds:cluster` > `quick-demo-db007-cluster` |
| 02 ssm | `aws:ssm:start-automation-execution` | `documentArn` = `arn:aws:ssm:REGION:COMPTE:document/<FailoverRunbook>` ; `documentParameters` = `{"AutomationAssumeRole": "<RunbookRoleArn>", "DBClusterIdentifier": "quick-demo-db007-cluster"}` ; `maxDuration` = 5 minutes | aucune |
| 03 | `aws:rds:failover-db-cluster` | aucun | `aws:rds:cluster` > `quick-demo-db007-aurora` |

La vérification et l'observateur (même type d'action pour les deux : `aws:ssm:start-automation-execution`, sans cible) :

| Action | *Start after* | `documentArn` | `maxDuration` |
|---|---|---|---|
| `Check01` | aucune | `arn:aws:ssm:REGION:COMPTE:document/<PreFailoverCheckRunbook>` | 5 minutes |
| `Wait01` | `Failover01` | `arn:aws:ssm:REGION:COMPTE:document/<PostFailoverWaitRunbook>` | 30 minutes |

Les deux prennent les mêmes `documentParameters` (pour la 01) : `{"AutomationAssumeRole": "<RunbookRoleArn>", "ResourceType": "instance", "ResourceId": "quick-demo-db007-standby", "ParameterName": "/db007/fis/01/before"}`. Pour un cluster : `"ResourceType": "cluster"`, son identifiant, et le paramètre de sa version. Ajoutez ensuite *Start after* `Check01` sur `Failover01`.

> 💬 *Cinq écrans de console, ou 30 lignes de YAML dans Git. Les deux produisent le même modèle : la console pour comprendre, le code pour répéter.*
