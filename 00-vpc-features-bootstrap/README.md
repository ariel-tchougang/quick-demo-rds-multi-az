# 00: The Shared Network (VPC Bootstrap)

*Version française : [README.fr.md](README.fr.md) - Back to the demo: [../README.md](../README.md)*

**What it is:** the network shared by versions 01, 02 and 03: one VPC instead of three. The three versions can run side by side in the same Region (the race) without hitting the VPC quota (5 per Region by default, and your account may already use some).

**You don't deploy it by hand:** `scripts/deploy.sh` / `deploy.ps1` create it (stack `quick-demo-rds-00-vpc`, about 1 minute the first time) before the requested versions, and leave it as is when it already exists. `cleanup` deletes it last, once no version uses it anymore.

**To handle it alone:** `deploy --version 00` (PowerShell: `-Version 00`) creates only the shared network, ahead of time. `cleanup --version 00` deletes it, but only if no version uses it anymore.

## What It Creates

| Resource | CIDR | AZ | Used by |
|---|---|---|---|
| VPC `db007-vpc` | 10.0.0.0/16 | | all versions |
| Public subnet `db007-public-agents` (+ Internet gateway) | 10.0.0.0/24 | a | the three agents (public IP, Session Manager, no inbound rule) |
| Private subnet `db007-private-a` | 10.0.11.0/24 | a | 01, 02, 03 |
| Private subnet `db007-private-b` | 10.0.12.0/24 | b | 01, 02, 03 |
| Private subnet `db007-private-c` | 10.0.13.0/24 | c | 02, 03 |

No NAT gateway (cost): the agents sit in the public subnet, the databases have no route to the Internet. This stack is free: VPCs, subnets, route tables and Internet gateways aren't billed.

## What Each Version Keeps for Itself

- **Its DB subnet group:** 01 takes A and B (2 AZs: primary + standby), 02 and 03 take A, B and C.
- **Its security groups:** database 01 accepts PostgreSQL only from agent 01, and so on. The VPC is shared, the access isn't.
- Its database and its agent.

## Exports

| Export | Value |
|---|---|
| `quick-demo-rds-00-vpc-VpcId` | the VPC |
| `quick-demo-rds-00-vpc-PublicSubnetId` | the agents' subnet |
| `quick-demo-rds-00-vpc-PrivateSubnetAId`, `-BId`, `-CId` | the database subnets |
| `quick-demo-rds-00-vpc-SubnetAzMap` | `10.0.11.0/24=eu-west-1a,...`: lets the agent show the AZ of a database IP, live |

The versions import them with `Fn::ImportValue`, through their `NetworkStackName` parameter (default `quick-demo-rds-00-vpc`).

## The Catch: Exports Bind the Stacks

While a version imports an export, CloudFormation refuses to delete the 00 stack or to change that export. It's the protection you want (no VPC pulled out from under a running database), but it sets the order:
- **Create:** 00 first, then the versions. The deploy script does it.
- **Delete:** the versions first, then 00. The cleanup script does it. By hand in the console, same order: the **Exports** page of CloudFormation shows which stacks still import each export.
