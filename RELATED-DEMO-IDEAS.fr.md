# Versions futures et idées de démos connexes

*English version: [RELATED-DEMO-IDEAS.md](RELATED-DEMO-IDEAS.md) - Retour à la démo : [README.fr.md](README.fr.md)*

Des idées apparues en construisant la mission DB007. Chacune reste une **quick demo** à part entière (15 à 20 minutes maximum), avec une histoire concrète. Rien ici n'est encore construit, sauf l'idée 6, devenue la [version 04](04-chaos-engineering-with-aws-fis/README.fr.md).

## Future version 05 : Aurora Global Database (pour le module RTO/RPO)

**Où elle se place :** dans la partie du cours consacrée au RTO et au RPO. Les versions 01 à 03 survivent à la perte d'un **data center** avec un RPO = 0. La version 05 répond à la question suivante du CTO de DataCorp : *« Et si toute la Région tombe ? »*

**Ce que c'est :** une Région primaire (le writer) et une ou plusieurs Régions secondaires (clusters en lecture seule). La réplication se fait au niveau du stockage, avec un retard typiquement inférieur à une seconde.

**Deux opérations très différentes, qui sont le cœur de la leçon :**

| Opération | Quand | RPO | RTO |
|---|---|---|---|
| **Switchover** (planifiée) | maintenance, rotation de Région, test de PRA | 0 : les secondaires se mettent à jour avant l'inversion des rôles | minutes |
| **Failover** (non planifiée, « allow data loss ») | la Région primaire est perdue | **le retard de réplication à cet instant** : typiquement une seconde environ, parfois plus | minutes |

**L'effet recherché :** pour la première fois, le rapport de mission DB007 n'afficherait **pas** un RPO = 0. Lors d'une bascule non planifiée sous charge d'écriture, les dernières écritures confirmées dans l'ancienne Région primaire peuvent ne pas avoir atteint la secondaire : l'agent les liste comme **écritures confirmées perdues**. Les apprenants *voient* ce que veut dire un RPO « d'environ une seconde », chiffres à l'appui, et pourquoi un switchover et un failover ne sont pas la même chose.

**Pour le tableau de synthèse RTO/RPO du cours :**

| Mécanisme | Protège contre | RPO | RTO |
|---|---|---|---|
| Multi-AZ (versions 01 à 03) | perte d'un data center | 0 | 30 à 120 s |
| Global Database, switchover | changement de Région planifié | 0 | minutes |
| Global Database, failover | perte d'une Région | une seconde environ | minutes |
| Sauvegardes et PITR ([idée 4](#4-une-sauvegarde-nest-pas-de-la-haute-disponibilité-et-le-multi-az-réplique-vos-erreurs)) | erreur humaine, corruption | environ 5 minutes | dizaines de minutes |

**La seconde mesure : la vitesse de réplication entre Régions.** Le même `db007 lag` que dans les versions 02 et 03, mais le reader est dans **une autre Région**. Les apprenants comparent, avec le même outil : quelques millisecondes entre AZ (02, 03), et combien entre des Régions distantes de centaines de kilomètres ? AWS annonce un retard de réplication Global Database typiquement **inférieur à une seconde** : la démo le montre en direct, sous charge d'écriture.
- **Équitable entre Régions :** l'agent prend le milieu de la requête qui voit la ligne, ce qui compense l'aller-retour réseau entre Régions (quelques dizaines de millisecondes, par exemple Irlande - Francfort). Pour le montrer, le rapport donne aussi l'aller-retour mesuré avec un `SELECT 1`, pour que les apprenants séparent *distance réseau* et *retard de réplication*.
- **Comparer avec AWS :** la métrique `AuroraGlobalDBReplicationLag` du cluster secondaire.
- **Le lien avec le RPO :** ce retard, c'est exactement la donnée en jeu lors d'une bascule non planifiée. On le mesure d'abord avec `db007 lag`, puis on déclenche la bascule et on le retrouve dans le rapport de mission sous la forme d'*écritures confirmées perdues* : les deux mesures racontent la même histoire.

**À concevoir avant de construire :**
- **Endpoints :** vérifier le **global writer endpoint** (un seul nom qui suit la Région primaire après un switchover ou un failover) dans les Régions utilisées. Sinon, l'agent doit se reconnecter à l'endpoint de la nouvelle Région.
- **Réseau :** l'agent doit joindre le cluster des deux Régions (un agent par Région, ou peering VPC / Transit Gateway).
- **Coût et classes :** deux Régions, transfert de données entre Régions, et classes d'instance supportées par Global Database (vérifier la liste : les petites classes burstables peuvent ne pas être éligibles).
- **Agent :** un mode `global` (switchover et failover avec l'option `--allow-data-loss`, topologie des deux Régions), et `db007 lag` pointé sur le reader de la Région secondaire (l'affichage de l'aller-retour à ajouter).

## 1. RDS Proxy (sa propre démo)

**Pourquoi une démo séparée.** La valeur principale de RDS Proxy n'a rien à voir avec le Multi-AZ : le **regroupement et le multiplexage des connexions** (le cas classique : des centaines d'invocations Lambda qui ouvriraient chacune une connexion et épuiseraient `max_connections`), l'**authentification IAM**, et les identifiants gardés dans **Secrets Manager**. La bascule n'en est qu'une facette.

**Ce qu'il apporte quand même à une bascule.** L'intuition *« le proxy n'est qu'un client de l'endpoint de la base, donc le changement de CNAME est aussi transparent pour lui que pour les autres »* n'est vraie qu'en partie :
- Le proxy **n'attend pas le DNS** de l'endpoint de la base : il surveille lui-même les instances et redirige vers la nouvelle primaire dès qu'elle est prête.
- Les clients se connectent à l'**endpoint du proxy, qui ne change jamais** : aucun cache DNS côté client ne peut les retarder (un vrai problème avec certains pilotes, JDBC par exemple).
- Il **garde ouvertes les connexions client inactives** pendant la bascule : seules les transactions en cours sont coupées.
- AWS annonce des bascules **jusqu'à 66 % plus rapides** avec RDS Proxy (RDS et Aurora Multi-AZ). Avec un Multi-AZ DB cluster, les opérations planifiées (mises à jour mineures) descendent à **environ une seconde** d'interruption, parce que l'essentiel des ~35 secondes restantes vient de la propagation DNS.

**Pourquoi pas dans la mission DB007.** L'agent DB007 ouvre une nouvelle connexion et refait une résolution DNS à chaque écriture : il minimise déjà l'écart DNS, donc une comparaison avec et sans proxy ne montrerait pas grand-chose. Le gain devient visible avec un client qui garde un **pool de connexions longues**, ce qui est justement le sujet d'une démo RDS Proxy.

**Esquisse de démo (~15 min).**
1. *Tempête de connexions* : une fonction Lambda invoquée massivement contre une petite instance, sans le proxy (`too many connections`), puis avec (le proxy multiplexe).
2. *Bascule avec un client à pool* : le même client à pool, bascule sans puis avec le proxy. Comparer les interruptions.

**Réutilisation :** le Multi-AZ DB cluster de la version 02 ou le cluster Aurora de la version 03 comme cible, le rapport de l'agent DB007 comme instrument de mesure.

## 2. Aurora (encore plus rapide avec RDS Proxy ou les pilotes AWS Advanced Wrapper)

**Construit :** la [version 03](03-aurora-postgresql/README.fr.md) montre la bascule d'Aurora avec un client standard (une trentaine de secondes, au coude-à-coude avec la version 02 dans la course).

**Également construit :** `db007 lag` mesure, en version 03, le temps qu'une écriture commitée met à devenir lisible sur le reader (et en version 02 sur les standbys lisibles).

**Ce qui reste à montrer :** une fois que le stockage partagé supprime tout rattrapage, il reste la mise à jour DNS de l'endpoint et la reconnexion du client. Deux façons de les supprimer :
- **RDS Proxy** devant le cluster Aurora (idée 1).
- Les pilotes **AWS Advanced Wrapper** (JDBC, Python...), qui connaissent la topologie du cluster, détectent eux-mêmes la bascule et se connectent directement au nouveau writer, sans attendre le DNS.

**Esquisse de démo :** la version 03 avec un second agent qui passe par RDS Proxy (ou par un pilote wrapper), en course contre l'agent standard sur la même bascule : même base, même bascule, des RTO très différents. Leçon : le RTO est aussi un choix côté client.

## 3. Read replica n'est pas Multi-AZ

**La confusion qu'elle dissipe :** un read replica est **asynchrone** (RPO > 0 : le retard de réplication), **lisible**, promu **manuellement**, et peut vivre dans une autre Région. Le Multi-AZ est synchrone (01), semi-synchrone (02) ou à quorum (03), automatique, et conçu pour la disponibilité.

**Esquisse de démo :** un réplica, la métrique `ReplicaLag` dans CloudWatch sous charge d'écriture, puis une promotion manuelle : le réplica promu devient une nouvelle base indépendante, avec un nouvel endpoint. Les applications doivent être reconfigurées.

## 4. Une sauvegarde n'est pas de la haute disponibilité (et le Multi-AZ réplique vos erreurs)

**Histoire :** un stagiaire lance `DELETE FROM orders;` sans `WHERE`. Le Multi-AZ réplique la suppression vers la standby **de façon synchrone** : la haute disponibilité ne protège pas contre les erreurs humaines.

**Esquisse de démo :** restauration à un instant donné (PITR) à la minute qui précède l'erreur. La restauration crée une **nouvelle instance avec un nouvel endpoint** : RTO de plusieurs dizaines de minutes, RPO d'environ 5 minutes (dernier instant restaurable). Chaque mécanisme a son rôle : le Multi-AZ pour les pannes, les sauvegardes et le PITR pour les erreurs et la corruption. Trouve sa place dans le module RTO/RPO, à côté de la version 05.

## 5. Le client qui ne revient jamais

**Histoire :** après la bascule, la base est revenue... mais une application reste en panne. Elle avait mis en cache l'IP de l'ancienne primaire (DNS mis en cache pour toujours, ou un pool qui ne revalide jamais ses connexions).

**Esquisse de démo :** une variante volontairement « mal configurée » de l'agent, côte à côte avec l'agent normal pendant une bascule : l'un revient, l'autre non tant qu'on ne le redémarre pas. Leçon : le RTO dépend aussi du client (TTL DNS, délais d'attente, validation du pool), et c'est une des raisons d'être de RDS Proxy (idée 1). Cas réel vu sur la version 02 : un COMMIT bloqué sur l'ancien writer a retenu le client 90 s alors que la base était revenue après 16 s (l'agent a maintenant un délai de 3 s par écriture ; le désactiver donnerait la variante « mal configurée »).

## 6. Chaos engineering avec AWS FIS

**Construit :** [version 04](04-chaos-engineering-with-aws-fis/README.fr.md), un modèle d'expérience par version, plus la course. Reste ouvert : une condition d'arrêt sur une alarme CloudWatch, pour une expérience plus longue (une série de bascules avec `aws:fis:wait`).

**Pour les formations CloudOps :** déclencher la même bascule depuis un modèle d'expérience **AWS Fault Injection Service** (actions RDS comme le reboot avec bascule forcée, ou la bascule d'un cluster), avec une **condition d'arrêt** sur une alarme CloudWatch. La bascule devient une expérience reproductible, planifiée et auditée, plutôt qu'un clic manuel. Vérifier quelles actions RDS FIS supporte pour chaque type de déploiement.

**Réutilisation :** les versions 01 à 03 comme cibles, l'agent DB007 pour mesurer.

## 7. Blue/Green Deployments pour les mises à jour

**Histoire :** DataCorp doit passer PostgreSQL à une nouvelle version majeure sans fenêtre de maintenance. RDS Blue/Green Deployments prépare une copie synchronisée (green), puis une **bascule** (switchover), typiquement en moins d'une minute, avec les mêmes noms d'endpoint.

**Réutilisation :** l'agent DB007 mesure l'interruption de la bascule exactement comme une panne, et prouve qu'aucune écriture confirmée n'est perdue.
