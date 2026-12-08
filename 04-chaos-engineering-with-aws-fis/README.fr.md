# Version 04 : chaos engineering avec AWS FIS

*English version: [README.md](README.md) - Vue d'ensemble et les versions : [../README.fr.md](../README.fr.md)*

**Histoire :** le CTO de DataCorp a vu la bascule. Maintenant, c'est l'équipe conformité qui pose une question : *« D'accord, vous avez cliqué sur un bouton une fois. Pouvez-vous refaire le même test chaque mois, de la même façon, avec une trace d'audit ? »* DB007 transforme la bascule en **expérience** : un modèle AWS Fault Injection Service (FIS), versionné dans CloudFormation, lancé en un clic, journalisé et visible dans CloudTrail.

**Format :** 50/50. CloudFormation crée les modèles d'expérience avant le cours. En cours : la console FIS pour les lancer, le shell de l'agent pour mesurer. [L'annexe](#annexe--construire-un-modèle-à-la-main-dans-la-console) montre comment construire les mêmes modèles à la main, en direct, dans la console.

**Durée :** environ 12 minutes pour une version, +3 minutes pour la course. **Prérequis :** la ou les versions ciblées, déployées comme d'habitude (01, 02, 03 ou `all`).

## Ce que la stack crée

| Modèle d'expérience (tag `Name`) | Action FIS | Cible |
|---|---|---|
| `DB007-01-reboot-with-failover` | `aws:rds:reboot-db-instances`, `forceFailover = true` | l'instance `quick-demo-db007-standby` |
| `DB007-02-native-failover` | `aws:rds:failover-db-cluster` | le Multi-AZ DB cluster `quick-demo-db007-cluster` |
| `DB007-02-ssm-failover` | `aws:ssm:start-automation-execution` | le même cluster, via un runbook (plan B) |
| `DB007-03-aurora-failover` | `aws:rds:failover-db-cluster` | le cluster Aurora `quick-demo-db007-aurora` |
| `DB007-race-02-native` (ou `-ssm`) | les trois actions ci-dessus, **en parallèle** | les trois bases |

En plus :
- le **rôle d'expérience**, endossé par FIS : politique gérée AWS `AWSFaultInjectionSimulatorRDSAccess`, plus les droits pour le runbook et les logs ;
- le **runbook** du plan B, avec son propre rôle, qui ne peut basculer que `quick-demo-db007-cluster` ;
- le log group `/aws/fis/quick-demo-db007` (7 jours).

La stack est **indépendante** : elle n'importe rien et désigne ses cibles par ARN (les identifiants de 01, 02 et 03 sont fixes). Créez-la avant ou après les versions. Un modèle dont la base n'existe pas échoue simplement au démarrage (*target resolution*), rien d'autre ne casse.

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
- **Actions :** `aws:rds:reboot-db-instances`, paramètre `forceFailover = true` : exactement le *Reboot with failover* de la console, mis par écrit.
- **Targets :** l'ARN de `quick-demo-db007-standby`, type de ressource `aws:rds:db`.
- **Service access :** le rôle d'expérience. FIS agit **avec ce rôle**, pas avec votre identité.
- **Stop conditions :** aucune (pourquoi : voir plus bas).
- **Logs :** le log group `/aws/fis/quick-demo-db007`.

> 💬 *La dernière fois, j'ai cassé le primaire d'un clic. Un clic, ça ne se relit pas, ça ne se rejoue pas à l'identique, ça ne se planifie pas. Ce modèle, c'est du code : il est dans Git, il passe en revue, et il s'exécute pareil à chaque fois.*

### 2. Activité normale (1 min)
Dans l'agent (SessionManagerUrl de la version) :
```bash
db007 run
```

### 3. Sabotage contrôlé, par l'expérience (30 s)
Console FIS > le modèle > **Start experiment** > confirmez. Ou bien la commande `Start01` des sorties, dans CloudShell.

L'expérience passe par `Initiating`, `Running`, puis `Completed`, en quelques secondes.

> **`Completed` veut dire « demande acceptée », pas « bascule faite ».** Les actions RDS de FIS (`reboot-db-instances`, `failover-db-cluster`) font un appel d'API et se terminent : RDS exécute la bascule ensuite, à son rythme. La ligne `DOWN` suit en général en quelques secondes, parfois bien plus tard (voir la version 02 plus bas). Seul le runbook de `02-ssm` attend que le cluster soit de nouveau `available`.

### 4. Turbulences et reprise
Même spectacle qu'avec le clic manuel : `DOWN`, la ligne `DNS`, puis `BACK ... writes resumed after XX s`.
> 💬 *La base ne sait pas qui a appuyé sur la détente. La bascule est la même, donc le RTO est le même que lors de vos essais manuels.*

### 5. La preuve (2 min)
`Ctrl+C` : le rapport de mission, RPO = 0 et le RTO. Puis `db007 events` : les mêmes événements RDS qu'une bascule manuelle.

### 6. La trace d'audit (2 min), ce que le clic ne vous donnait pas
- **Console FIS > Experiments** > votre expérience : état, heures de début et de fin, onglet **Timeline** (l'action sous forme de barre).
- **CloudWatch > Log groups > `/aws/fis/quick-demo-db007`** : l'expérience en enregistrements JSON (début, cible résolue, début et fin de l'action).
- **CloudTrail > Event history**, nom d'événement `RebootDBInstance` (ou `FailoverDBCluster`) : l'appelant est le **rôle d'expérience**, pas une personne.

> 💬 *Trois réponses pour l'auditeur : qui (le rôle, lancé par qui), quoi (le modèle, versionné), quand (les logs). C'est la différence entre casser quelque chose et mener une expérience.*

## Version 02 : l'action native, puis le runbook

1. Dans l'agent de la 02 : `db007 run`. Lancez **`DB007-02-native-failover`**.
2. `Completed`, et une ligne `BACK` dans l'agent : l'action native fonctionne sur un Multi-AZ DB cluster, même si la documentation ne cite qu'Aurora.
   - **Une bascule à la fois.** Après une bascule, RDS reconstruit l'ancien writer en reader pendant environ **10 à 15 minutes** (`db007 events` : *Recovery of the DB instance has started*, puis *... is complete*). Une bascule demandée pendant ce temps est acceptée (l'expérience indique `Completed`), puis **différée** jusqu'à ce que le cluster soit de nouveau sain. Vu en répétition : expérience à 12:35, bascule à 12:42, juste après *Recovery of the DB instance is complete*. Attendez cet événement avant l'expérience suivante.
3. Lancez ensuite **`DB007-02-ssm-failover`** (la bascule repart dans l'autre sens). Le chemin est plus long : FIS > Systems Manager Automation > API RDS. Montrez **Systems Manager > Automation** > l'exécution : trois étapes, `Failover`, `LetItStart` (15 s), `WaitUntilAvailable`. L'action FIS reste `Running` jusqu'à ce que le cluster soit de nouveau `available` : dans la **Timeline**, la barre montre la durée de toute la bascule, pas seulement l'appel d'API.

> 💬 *FIS n'a pas une action pour tout. Un runbook l'étend à n'importe quelle API AWS : si vous savez le scripter, vous savez l'injecter.*

## La course (+3 min)

Nécessite `--version all` (les trois bases) et la stack FIS.

1. Un onglet Session Manager par agent (01, 02, 03), côte à côte. Dans chacun : `db007 run`.
2. Lancez **`DB007-race-02-native`** (ou `-ssm`) : **un clic, trois bascules dans la même seconde**. Le départ ne dépend plus de trois humains qui confirment trois boîtes de dialogue.
3. Regardez arriver les lignes `BACK`, puis `Ctrl+C` partout : trois rapports, trois RTO.
4. La **Timeline** de l'expérience : trois barres en parallèle.

Le modèle de course utilise la méthode 02 du paramètre `Race02Method` : `native` par défaut, `ssm` pour faire la course avec le runbook (`--parameter-overrides Race02Method=ssm` au déploiement de la stack).

## Pourquoi pas de condition d'arrêt ?

Une condition d'arrêt (stop condition) est une alarme CloudWatch surveillée **pendant** l'expérience : si elle se déclenche, FIS arrête les actions encore en cours. Ici, chaque action est un seul appel d'API, et une bascule ne s'arrête pas à mi-chemin : il n'y a rien à arrêter.

Les conditions d'arrêt comptent pour les pannes **longues** :
- un stress CPU de 10 minutes ;
- une perturbation réseau ;
- une série de bascules séparées par `aws:fis:wait`.

C'est là que se place le garde-fou classique : *« arrête si le taux d'erreur de l'application dépasse X »*.

> 💬 *En production, la question n'est pas « est-ce que je peux le casser ? » mais « comment j'arrête à temps si ça se passe plus mal que prévu ? ». La condition d'arrêt, c'est le frein d'urgence.*

## Checklist de répétition

- [ ] La stack FIS se déploie, et les sorties affichent les 5 commandes.
- [ ] `01` : expérience `Completed`, et votre RTO correspond à vos essais manuels.
- [ ] `02-native` : expérience `Completed`.
- [ ] `02-ssm` : `Completed` ; l'exécution Automation montre ses 3 étapes.
- [ ] `03` : expérience `Completed`.
- [ ] Le log group `/aws/fis/quick-demo-db007` reçoit les enregistrements de chaque expérience.
- [ ] CloudTrail : retrouvez l'événement de bascule et son appelant (comptez quelques minutes avant qu'il apparaisse).
- [ ] La course.

## Dépannage

| Symptôme | Cause / solution |
|---|---|
| L'expérience échoue tout de suite : *target resolution* / aucune cible trouvée | La version ciblée n'est pas déployée (ou est en cours de suppression). La course a besoin des trois |
| L'expérience est `Completed` mais l'agent reste `UP` pendant des minutes | Normal sur la 02 juste après une autre bascule : RDS la diffère jusqu'à ce que l'ancien writer ait récupéré (`db007 events`). Pour vérifier que la demande est partie : CloudTrail > `FailoverDBCluster`, appelant = le rôle d'expérience |
| `02-native` échoue | L'action n'est documentée que pour Aurora, et a fonctionné sur la 02 en décembre 2026. Si AWS change cela : utilisez `02-ssm`, et `Race02Method=ssm` |
| `02-ssm` échoue : *AccessDenied* sur `iam:PassRole` ou `ssm:StartAutomationExecution` | Le rôle d'expérience de la stack a été modifié : redéployez la stack |
| `02-ssm` échoue dans le runbook (console Automation) | Ouvrez l'étape en échec : en général, le cluster n'était pas `available` au lancement (bascule déjà en cours) |
| Aucun enregistrement dans le log group | La livraison des logs prend un moment : attendez 1 minute. Toujours rien ? Vérifiez l'instruction `DeliverExperimentLogs` du rôle d'expérience |
| *Start experiment* est refusé (permissions) | Votre propre identité a besoin de `fis:StartExperiment` et de `iam:PassRole` sur le rôle d'expérience |

## Coût et nettoyage

FIS facture **à la minute d'action** (voir la page de tarification AWS FIS pour votre Région) : quelques centimes par expérience. Les étapes du runbook restent dans l'offre gratuite de Systems Manager Automation pour cet usage. Les modèles, les rôles et le runbook ne coûtent rien tant qu'ils ne servent pas.

Les scripts de nettoyage des versions ne touchent pas à cette stack. Supprimez-la à part :
```bash
aws cloudformation delete-stack --stack-name quick-demo-rds-04-fis --profile main --region eu-west-1
```
Le log group part avec elle. Les expériences déjà lancées restent listées dans la console FIS (historique), sans coût.

## Annexe : construire un modèle à la main dans la console

Pour montrer en direct comment un modèle se construit. La stack a déjà créé le rôle, le runbook et le log group : réutilisez-les (voir les sorties `ExperimentRoleArn`, `RunbookName`, `RunbookRoleArn`, `ExperimentLogGroup`).

Console FIS > **Experiment templates** > **Create experiment template** :

1. **Template details :** une description (par ex. *DB007 01 à la main*) et un nom. Account targeting : ce compte.
2. **Actions and targets :**
   - **Add action :** un nom (lettres, chiffres, tirets, underscores, par ex. `Failover01`), le **type d'action**, ses **paramètres**, puis **Save**. FIS crée une cible pour elle.
   - **Modifier la cible :** type de ressource, méthode **Resource IDs**, puis choisir la base. Mode de sélection : toutes. **Save**.
   - Experiment options : empty target resolution mode **Fail**.
3. **Service access :** **Use an existing IAM role** > le `ExperimentRoleArn` de la stack.
4. **Optional settings :** stop conditions : aucune. **Logs :** CloudWatch Logs > `/aws/fis/quick-demo-db007`. Tags : `Name` = un nom pour le retrouver dans la liste.
5. **Review and create :** confirmez.

Les valeurs, par modèle :

| Modèle | Type d'action | Paramètres | Cible (type de ressource > ressource) |
|---|---|---|---|
| 01 | `aws:rds:reboot-db-instances` | `forceFailover` = `true` | `aws:rds:db` > `quick-demo-db007-standby` |
| 02 native | `aws:rds:failover-db-cluster` | aucun | `aws:rds:cluster` > `quick-demo-db007-cluster` |
| 02 ssm | `aws:ssm:start-automation-execution` | `documentArn` = `arn:aws:ssm:REGION:COMPTE:document/<RunbookName>` ; `documentParameters` = `{"DBClusterIdentifier": "quick-demo-db007-cluster", "AutomationAssumeRole": "<RunbookRoleArn>"}` ; `maxDuration` = 15 minutes | aucune |
| 03 | `aws:rds:failover-db-cluster` | aucun | `aws:rds:cluster` > `quick-demo-db007-aurora` |
| Course | les trois actions ci-dessus, **sans** *Start after* (elles démarrent ensemble) | comme ci-dessus | une cible par action |

> 💬 *Cinq écrans de console, ou 30 lignes de YAML dans Git. Les deux produisent le même modèle : la console pour comprendre, le code pour répéter.*
