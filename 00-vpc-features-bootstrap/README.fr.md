# 00 : le réseau partagé (bootstrap VPC)

*English version: [README.md](README.md) - Retour à la démo : [../README.fr.md](../README.fr.md)*

**Ce que c'est :** le réseau commun aux versions 01, 02 et 03 : un seul VPC au lieu de trois. Les trois versions peuvent tourner côte à côte dans la même Région (la course) sans buter sur le quota de VPC (5 par Région par défaut, et votre compte en utilise peut-être déjà).

**Pas de déploiement à la main :** `scripts/deploy.sh` / `deploy.ps1` le créent (pile `quick-demo-rds-00-vpc`, environ 1 minute la première fois) avant les versions demandées, et le laissent tel quel s'il existe déjà. `cleanup` le supprime en dernier, quand plus aucune version ne l'utilise.

**Pour le gérer seul :** `deploy --version 00` (PowerShell : `-Version 00`) crée uniquement le réseau partagé, à l'avance. `cleanup --version 00` le supprime, mais seulement si plus aucune version ne l'utilise.

## Ce qu'il crée

| Ressource | CIDR | AZ | Utilisée par |
|---|---|---|---|
| VPC `db007-vpc` | 10.0.0.0/16 | | toutes les versions |
| Subnet public `db007-public-agents` (+ Internet gateway) | 10.0.0.0/24 | a | les trois agents (IP publique, Session Manager, aucune règle entrante) |
| Subnet privé `db007-private-a` | 10.0.11.0/24 | a | 01, 02, 03 |
| Subnet privé `db007-private-b` | 10.0.12.0/24 | b | 01, 02, 03 |
| Subnet privé `db007-private-c` | 10.0.13.0/24 | c | 02, 03 |

Pas de NAT gateway (coût) : les agents sont dans le subnet public, les bases n'ont aucune route vers Internet. Cette pile est gratuite : VPC, subnets, tables de routage et Internet gateway ne sont pas facturés.

## Ce que chaque version garde pour elle

- **Son DB subnet group :** 01 prend A et B (2 AZ : primaire + standby), 02 et 03 prennent A, B et C.
- **Ses security groups :** la base 01 n'accepte PostgreSQL que depuis l'agent 01, et ainsi de suite. Le VPC est partagé, les accès ne le sont pas.
- Sa base et son agent.

## Exports

| Export | Valeur |
|---|---|
| `quick-demo-rds-00-vpc-VpcId` | le VPC |
| `quick-demo-rds-00-vpc-PublicSubnetId` | le subnet des agents |
| `quick-demo-rds-00-vpc-PrivateSubnetAId`, `-BId`, `-CId` | les subnets des bases |
| `quick-demo-rds-00-vpc-SubnetAzMap` | `10.0.11.0/24=eu-west-1a,...` : permet à l'agent d'afficher l'AZ d'une IP de base, en direct |

Les versions les importent avec `Fn::ImportValue`, via leur paramètre `NetworkStackName` (par défaut `quick-demo-rds-00-vpc`).

## Le piège : les exports lient les piles

Tant qu'une version importe un export, CloudFormation refuse de supprimer la pile 00 ou de modifier cet export. C'est la protection voulue (pas de VPC retiré sous les pieds d'une base en marche), mais elle impose l'ordre :
- **Création :** 00 d'abord, puis les versions. Le script de déploiement s'en charge.
- **Suppression :** les versions d'abord, puis 00. Le script de nettoyage s'en charge. À la main dans la console, même ordre : la page **Exports** de CloudFormation montre quelles piles importent encore chaque export.
