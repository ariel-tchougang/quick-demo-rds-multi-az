# Version 01 : Multi-AZ DB instance (primaire + standby)

*English version: [README.md](README.md) - Vue d'ensemble et la course : [../README.fr.md](../README.fr.md)*

**Durée :** environ 12 minutes. **Topologie :** une primaire en AZ a, une standby en AZ b, réplication synchrone au niveau du stockage. La standby **n'est pas lisible** : elle n'a pas d'endpoint, elle attend.

## Avant le cours

```bash
./scripts/deploy.sh --version 01 --profile main --region eu-west-1
```
```powershell
.\scripts\deploy.ps1 -Version 01 -AwsProfile main -Region eu-west-1
```
Environ 15 minutes (plus environ 1 minute la première fois : le script crée d'abord le [réseau partagé](../00-vpc-features-bootstrap/README.fr.md)). Ouvrir les deux liens affichés à la fin : **SessionManagerUrl** (shell de l'agent) et **DatabaseConsoleUrl** (la base dans la console RDS).

## La démo (~12 min)

### 1. Briefing de mission (1 min)
Console RDS > `quick-demo-db007-standby` > onglet **Configuration** : *Multi-AZ : Yes*, et la **zone secondaire**.
> 💬 *Deux copies de la base dans deux data centers. Chaque écriture est répliquée de façon synchrone : l'application ne reçoit sa confirmation que lorsque les deux copies l'ont. C'est ce qui va nous donner un RPO = 0.*

### 2. Reconnaissance (1 min)
Shell de l'agent (SessionManagerUrl) :
```bash
db007 status
```
`PRIMARY` en AZ a, `standby` en AZ b (cachée : pas d'endpoint), et l'endpoint se résout vers une IP du subnet de l'AZ a.

### 3. Activité normale (1 min)
```bash
db007 run
```
Lignes `UP` : 5 écritures par seconde, toutes confirmées, primaire en AZ a.

### 4. Sabotage contrôlé (1 min)
Console RDS > **Actions** > **Reboot** > cocher **Reboot with failover** > **Confirm**.
> 💬 *On simule la perte du data center de la primaire. Personne ne touche à l'application.*

### 5. Zone de turbulences (1 min)
- `DOWN` en rouge : les écritures échouent. Le compteur affiche la panne en direct.
- Une ligne `DNS` en bleu : le **même nom d'endpoint** pointe maintenant vers une IP de l'**AZ b**.
> 💬 *RDS promeut la standby, puis met à jour l'enregistrement DNS de l'endpoint. Les clients ne changent rien : ils se reconnectent au même nom, qui mène désormais ailleurs.*

Le log de la répétition (panne de 15,8 s) se lit en trois phases, à montrer à l'écran :

| Phase | Lignes du log | Ce qui se passe |
|---|---|---|
| 0 à ~9 s | `Connection timed out`, `connection timeout expired` | L'ancienne primaire ne répond plus. Le client ne le sait qu'à l'expiration de ses timeouts. |
| +9 s | `DNS ... now -> 10.0.11.x (eu-west-1a), was 10.0.12.x (eu-west-1b)` | RDS bascule l'endpoint vers la standby. |
| 10 à ~15 s | `connection to server at "10.0.11.x" ... server closed` | Le client trouve la nouvelle IP, mais la base termine sa promotion et refuse encore les connexions. |

> 💬 *Le RTO vu par l'application = détection + bascule DNS + promotion. La détection dépend du client : ici, l'agent a des timeouts courts et réessaie toutes les 0,5 s. Une application sans timeout de connexion peut rester bloquée bien plus longtemps que la base.*

### 6. Reprise
`BACK ... writes resumed after XX s - new primary ... (AZ b)`. Ce XX est le RTO : la même mesure que dans le rapport de mission (première écriture en échec -> première écriture confirmée).

### 7. La preuve (2 min)
`Ctrl+C` : le **rapport de mission**.
- **RTO** : la panne mesurée. AWS annonce 60 à 120 s pour cette version ; répétition du 2026-11-23 (eu-west-1, base sans charge, deux bascules a -> b puis b -> a) : **17 s et 16 s**.
> 💬 *Dimensionnez votre RTO sur les 60-120 s d'AWS, pas sur le chiffre du jour : sous une vraie charge, avec des transactions à rejouer, la bascule prend plus longtemps.*
- **RPO: 0 - every acknowledged write survived** : N écritures confirmées, N retrouvées.
- **Writes in doubt** : les quelques écritures coupées pendant la panne. Certaines ont été commitées, d'autres non.
> 💬 *C'est la nuance clé : RPO = 0 veut dire « aucune écriture **confirmée** n'est perdue ». Une écriture qui n'a jamais reçu sa confirmation est incertaine par nature : l'application doit la retenter, idéalement de façon idempotente.*

### 8. La chronologie officielle d'AWS (1 min)
```bash
db007 events
```
Ou la console : onglet **Logs & events**. Comparer avec le RTO du rapport. Ce qu'a donné la répétition :

| Heure | Événement AWS | Côté application |
|---|---|---|
| 15:51:58 | | première écriture en échec |
| 15:52:00 | *Multi-AZ instance failover started* | |
| 15:52:13 | | `BACK` : écritures reprises (15,8 s) |
| 15:52:17 | *DB instance restarted* | |
| 15:52:38 | *The user requested a failover* + *Multi-AZ instance failover completed* | |

AWS compte 38 s, l'application a été coupée 15,8 s.
> 💬 *Deux horloges, deux usages. Les 15,8 s de l'agent sont le meilleur cas : une base sans charge, un client aux timeouts courts qui réessaie toutes les 0,5 s. Les 38 s d'AWS courent du début de la bascule jusqu'à ce que RDS la déclare terminée : c'est le décompte prudent, celui à retenir pour s'engager sur un RTO. Et sous une vraie charge, on vise la fourchette documentée : 60 à 120 s.*

### 9. Le nouvel ordre (30 s)
```bash
db007 status
```
`PRIMARY` en **AZ b**, standby (recréée) en **AZ a**.
> 💬 *Pas besoin de revenir en arrière : les rôles se sont simplement inversés. DataCorp peut dormir tranquille.*

### 10. (Optionnel) Teaser pour les modules suivants (30 s)
```bash
db007 lag
```
L'agent explique qu'il n'y a rien à mesurer : la standby n'est pas lisible.
> 💬 *Ici, la seconde copie ne fait qu'attendre. Les versions 02 et 03 la font travailler : leurs standbys servent des lectures. Question suivante : combien de temps avant qu'une écriture y devienne lisible ?*

## Checklist de répétition

- [ ] `db007 status` fonctionne juste après le déploiement (l'agent s'installe en 2 minutes environ).
- [ ] La console propose toujours **Reboot with failover** dans la boîte de dialogue Reboot.
- [ ] La ligne `DNS` apparaît pendant la panne, et l'AZ est affichée (pas `?`).
- [ ] Votre RTO, à citer en cours (et pour la course).

## Dépannage

| Symptôme | Cause / correction |
|---|---|
| *Reboot with failover* est grisé | L'instance n'est pas Multi-AZ, ou pas à l'état *Available* |
| Pas de ligne `DOWN` après le reboot | Le reboot a été fait sans l'option failover : un reboot simple coupe aussi, mais reste dans la même AZ |
| `BACK ... same primary` | Même cause : reboot sans failover |

Problèmes communs et nettoyage : [../README.fr.md](../README.fr.md#dépannage-toutes-les-versions).
