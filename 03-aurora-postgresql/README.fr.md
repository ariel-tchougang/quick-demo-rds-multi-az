# Version 03 : Aurora PostgreSQL (writer + reader, stockage partagé)

*English version: [README.md](README.md) - Vue d'ensemble et la course : [../README.fr.md](../README.fr.md)*

**Durée :** environ 12 minutes. **Topologie :** une instance writer et une instance reader dans deux AZ. La grande différence : le **stockage appartient au cluster**, pas aux instances. Il est répliqué 6 fois sur 3 AZ, et une écriture est durable dès que 4 des 6 copies l'ont. Les instances ne sont que du calcul : promouvoir le reader revient à brancher un nouveau calcul sur le même stockage, déjà à jour.

## Avant le cours

```bash
./scripts/deploy.sh --version 03 --profile main --region eu-west-1
```
```powershell
.\scripts\deploy.ps1 -Version 03 -AwsProfile main -Region eu-west-1
```
Environ 15 à 20 minutes (plus environ 1 minute la première fois : le script crée d'abord le [réseau partagé](../00-vpc-features-bootstrap/README.fr.md)). Ouvrir les deux liens affichés à la fin : **SessionManagerUrl** (shell de l'agent) et **DatabaseConsoleUrl** (le cluster Aurora dans la console RDS).

## La démo (~12 min)

### 1. Briefing de mission (1 min)
Console RDS > `quick-demo-db007-aurora` : une **instance Writer** et une **instance Reader**, dans deux AZ. Onglet **Connectivity & security** : un **writer endpoint** (l'endpoint du cluster) et un **reader endpoint**.
> 💬 *Avec Aurora, les données ne vivent pas dans les instances : elles vivent dans une couche de stockage partagée par le cluster, 6 copies sur 3 AZ. Un commit est confirmé quand 4 copies l'ont, on garde donc un RPO = 0. Le reader n'a rien à rattraper : il lit déjà le même stockage.*

### 2. Reconnaissance (1 min)
```bash
db007 status
```
`WRITER` dans une AZ, `reader` dans l'autre. Le writer endpoint se résout vers une IP de l'AZ du writer.

### 3. Activité normale (1 min)
```bash
db007 run
```

### 4. Sabotage contrôlé (1 min)
Console RDS > sélectionner le **cluster** (pas une instance) > **Actions** > **Failover** > **Confirm**.

### 5. Zone de turbulences, courte
`DOWN`, puis la ligne `DNS` : l'endpoint du cluster pointe maintenant vers l'ancien reader.

### 6. Reprise
`BACK ... writes resumed after XX s - new primary ...` : typiquement une **trentaine de secondes** ou moins.
> 💬 *L'essentiel de ce qui reste, c'est la mise à jour DNS de l'endpoint et la reconnexion du client. C'est pour ça qu'Aurora descend à quelques secondes avec RDS Proxy ou avec les pilotes AWS Advanced Wrapper, qui connaissent la topologie du cluster et n'attendent pas le DNS (voir [les idées connexes](../RELATED-DEMO-IDEAS.fr.md#2-aurora-encore-plus-rapide-avec-rds-proxy-ou-les-pilotes-aws-advanced-wrapper)).*

### 7. La preuve (2 min)
`Ctrl+C` : même rapport de mission que les autres versions, même **RPO = 0**, et le **RTO** à comparer. Même nuance sur les *writes in doubt*.

### 8. La chronologie officielle d'AWS (1 min)
```bash
db007 events
```
Ou la console : **Logs & events** : les événements de bascule du cluster et de ses instances.

### 9. Le nouvel ordre (30 s)
```bash
db007 status
```
L'ancien reader est maintenant le `WRITER` ; l'ancien writer est revenu en reader.

### 10. Bonus : en combien de temps les readers voient-ils une écriture ? (3 min)
```bash
db007 lag
```
Une écriture par seconde sur le writer. Pour chaque reader, l'agent affiche le temps avant que la ligne commitée y devienne **lisible**, et si une lecture lancée **immédiatement** après le COMMIT l'a manquée (`stale`). `Ctrl+C` : médiane, p95 et maximum par reader.

Comment il mesure : une seule horloge, celle de l'agent. Il écrit sur le writer, puis interroge chaque reader par **son propre endpoint d'instance** (le reader endpoint en choisirait un au hasard) jusqu'à voir la ligne. Aucune comparaison entre les horloges de deux serveurs.

> **L'effet recherché :** *durable n'est pas lisible.* Le stockage est partagé, il n'y a donc aucune donnée à copier, mais le reader doit encore appliquer le changement à son propre cache mémoire avant de pouvoir le servir.
> 💬 *Attendez-vous à quelques millisecondes (AWS annonce un retard de réplica typiquement bien inférieur à 100 ms ; mesurez le vôtre en répétition). C'est infime, mais ce n'est pas zéro : une application qui doit relire ce qu'elle vient d'écrire le lit **sur le writer endpoint**. Les readers servent les lectures qui tolèrent quelques millisecondes de retard : tableaux de bord, recherches, rapports.*

Comparer avec le chiffre d'AWS : console RDS > une instance reader > **Monitoring** > `AuroraReplicaLag`.

## Checklist de répétition

- [ ] La pile se crée sans erreur (version Aurora PostgreSQL par défaut, `db.t4g.medium`).
- [ ] La console propose **Actions > Failover** sur le cluster.
- [ ] Votre RTO, à comparer avec les versions 01 et 02.
- [ ] `db007 lag` : vos chiffres de lecture après écriture, à comparer avec la version 02.

## Dépannage

| Symptôme | Cause / correction |
|---|---|
| La pile échoue sur une instance : classe non supportée | Choisir une autre classe (paramètre `DBInstanceClass` : `db.t3.medium`, `db.r6g.large`...) |
| *Failover* n'est pas dans le menu Actions | Vous avez sélectionné une instance : sélectionner la ligne du cluster |
| `db007 status` montre 2 readers et aucun writer | En plein milieu d'une bascule : relancer quelques secondes plus tard |

Problèmes communs et nettoyage : [../README.fr.md](../README.fr.md#dépannage-toutes-les-versions).
