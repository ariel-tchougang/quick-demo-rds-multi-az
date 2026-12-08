# Quick Demo: RDS Multi-AZ - Mission DB007

*Version française : [README.fr.md](README.fr.md)*

**Story:** Agent **DB007**, elite IT consultant, is hired by **DataCorp**. The CTO has one question: *"If a data center goes down, how much data do we lose, and how long are we down?"* DB007 answers with a live proof: an application writes into the database non-stop, he breaks the primary, and the numbers come out of the mission report. **RPO** (data lost) and **RTO** (time down), measured, not promised.

**Format:** 50/50. CloudFormation and a script prepare everything before class (database + agent workstation). In class: the RDS console to break things, a Session Manager shell to watch the agent.

## Three Versions, One Agent

| | [01 - Multi-AZ DB instance](01-standby-multi-az/README.md) | [02 - Multi-AZ DB cluster](02-multi-az-db-cluster/README.md) | [03 - Aurora PostgreSQL](03-aurora-postgresql/README.md) |
|---|---|---|---|
| Topology | 1 primary + 1 **standby**, 2 AZs | 1 writer + 2 **readable standbys**, 3 AZs | 1 writer + 1 reader; **shared storage**, 6 copies over 3 AZs |
| Where durability comes from | synchronous replication to the standby | semi-synchronous: a commit waits for at least one reader | storage quorum: a commit waits for 4 copies out of 6 |
| Standby usable for reads | no (no endpoint) | yes (reader endpoint) | yes (reader endpoint) |
| Typical failover (AWS) | 60 to 120 seconds | under 35 seconds | around 30 seconds or less |
| RPO | 0 | 0 | 0 |
| Failover in the console | Actions > Reboot > **Reboot with failover** | Actions > **Failover** | Actions > **Failover** |
| Instance classes (here) | all (`db.t4g.micro`) | only classes with local NVMe (`db.c6gd.medium`) | Aurora classes (`db.t4g.medium`) |
| Creation time | about 15 minutes | about 20 to 25 minutes | about 15 to 20 minutes |
| Demo duration | about 12 minutes | about 12 minutes | about 12 minutes |

Each version is **independent**: its own stack, its own database, its own agent, its own security groups. Show one, two or three of them, including the **race** below. They share one network, [00-vpc-features-bootstrap](00-vpc-features-bootstrap/README.md): one VPC instead of three, so all three fit in the same Region without hitting the VPC quota.

> In real life, the readable standbys of 02 and the readers of 03 are a bonus on top of high availability (read scaling). This demo focuses on what all three share: surviving the loss of the primary.

**And then: [04 - Chaos engineering with AWS FIS](04-chaos-engineering-with-aws-fis/README.md).** The same failovers, as AWS FIS experiment templates: one per version (two for 02: the native action and an Automation runbook), plus the race in one click. Repeatable, logged, audited. Its own stack, on top of the deployed versions.

## Files

| File | Role |
|---|---|
| [agent/db007_agent.py](agent/db007_agent.py) | The DB007 agent, shared by all versions: `db007 status`, `run` (`--load` for background write load), `failover`, `events`, `lag` |
| [00-vpc-features-bootstrap/](00-vpc-features-bootstrap/) | The shared network (VPC, subnets), exported to the versions |
| [01-standby-multi-az/](01-standby-multi-az/) | Template + README (EN/FR) of version 01 |
| [02-multi-az-db-cluster/](02-multi-az-db-cluster/) | Template + README (EN/FR) of version 02 |
| [03-aurora-postgresql/](03-aurora-postgresql/) | Template + README (EN/FR) of version 03 |
| [04-chaos-engineering-with-aws-fis/](04-chaos-engineering-with-aws-fis/) | Template (FIS experiments, own stack `quick-demo-rds-04-fis`) + README (EN/FR) of version 04 |
| [scripts/deploy.sh](scripts/deploy.sh) / [.ps1](scripts/deploy.ps1) | `--version` required: `00` (the shared network alone), or the shared network then `01`, `02`, `03`, `both` (01+02) or `all`, in parallel. Injects the agent into the templates |
| [scripts/cleanup.sh](scripts/cleanup.sh) / [.ps1](scripts/cleanup.ps1) | `--version` required, same choices: deletes the versions, then the shared network once no version uses it |
| [RELATED-DEMO-IDEAS.md](RELATED-DEMO-IDEAS.md) | Future version 05 (Aurora Global Database) and related demos (RDS Proxy, read replicas, FIS...) |

## What the Agent Proves (and How)

- **RPO, proven:** the agent keeps the list of every write whose COMMIT was **acknowledged**. After the failover, it checks that each one is in the database. Writes cut during the failure, never acknowledged, are counted apart: they are not data loss, since the application never got a confirmation.
- **RTO, measured:** from the first failed write to the first acknowledged one, with a fixed retry every 0.5 s (precision: about 2 to 3 seconds: 2 s to connect, 3 s for a write to answer). A write that gets no answer within 3 s is abandoned and counted *in doubt*: without that deadline, a COMMIT stuck on the old writer holds the client long after the database is back (90 s instead of 16 s, seen on version 02).
- **The mechanism, shown:** every second the agent resolves the endpoint. You see the DNS name stay the same while its IP moves to another AZ: that's how every client follows the failover without changing its configuration.
- **Read after write, measured (`db007 lag`, versions 02 and 03):** the time until a committed write becomes readable on each reader, measured with the agent's single clock, plus the share of immediate reads that missed it. *Durable is not readable.*
- **No password anywhere:** RDS generates the password and keeps it in Secrets Manager (`ManageMasterUserPassword`). The agent reads it with the role of its instance.

The agent opens a new connection for each write, as a well-behaved client: it never keeps a dead connection or a stale DNS answer. Applications with long-lived connection pools behave differently: see [RDS Proxy in the related ideas](RELATED-DEMO-IDEAS.md#1-rds-proxy-its-own-demo).

## Before Class (30 min ahead)

```bash
./scripts/deploy.sh --version 01 --profile main --region eu-west-1      # or 00, 02, 03, both, all
```
```powershell
.\scripts\deploy.ps1 -Version 01 -AwsProfile main -Region eu-west-1
```
The script first creates the shared network (stack `quick-demo-rds-00-vpc`, about 1 minute the first time, nothing to do afterwards), then the versions. `--version` has no default: without it, the script only shows its usage. `--version 00` creates the shared network alone, ahead of time. At the end, it prints the **SessionManagerUrl** of each agent and the **DatabaseConsoleUrl**. Open them before class. The agent finishes installing about 2 minutes after the stack.

## The Race (+3 min)

The finale that makes the differences visible. With `--version all`: a three-way race. With `--version both`: 01 against 02.

1. One Session Manager tab per agent, side by side (01, 02, 03). In each: `db007 run --load`, then let it run **2 minutes** (see below).
2. One RDS console tab per database, with the dialog open: *Reboot with failover* for 01, *Failover* for 02 and 03. Or one extra shell per agent with `db007 failover` ready to type. Or, in one click, the race experiment of [version 04 (AWS FIS)](04-chaos-engineering-with-aws-fis/README.md#the-race-3-min).
3. Confirm them all **at the same time**.
4. Watch the `BACK` lines arrive.
5. `Ctrl+C` everywhere: three mission reports, the same RPO (0), three RTOs.

**Idle or loaded?** Measured on small **idle** databases (eu-west-1, December 2026): 03 comes back in about **2.5 s**, 01 and 02 both in about **17 to 21 s**. With nothing to recover, what's left for 01 and 02 is the same fixed part: failure detection, then the DNS update. AWS's figures (01: 60 to 120 s, 02: under 35 s) assume a **real workload**: the more unwritten data and WAL, the longer 01 recovers before it can open. That's what `--load` is for: 2 background workers write ~2 MB transactions non-stop (table `db007_ballast`, capped at ~100 MB), on their own connections, and the `UP` lines show their throughput. Let it run 2 minutes so dirty pages and WAL pile up before the failover. **The effect under load is still to be measured in rehearsal**: write your idle and loaded numbers down side by side.

> Load and accuracy: if `DOWN ... no answer after 3s` lines show up **before** the failover, the database is saturated: use `--load 1`. On Aurora (03), heavy writes are billed as I/O: a few minutes cost cents, not more.

> **Version 02, one failover at a time:** after a failover, the former writer is rebuilt as a reader (event *Recovery of the DB instance has started*, then *... is complete*): about **10 to 15 minutes**. A new failover requested in that window is **accepted, then deferred** until the cluster is healthy again (seen in rehearsal: requested at 12:35, done at 12:42). Before a new run, `db007 events` must show *Recovery of the DB instance is complete*. The experiments of [version 04](04-chaos-engineering-with-aws-fis/README.md#an-experiment-in-three-acts) check it for you, and refuse to fail over until then.

> 💬 *Same promise on data (RPO 0), three architectures. 01: the standby must start up as a primary. 02: the standbys are PostgreSQL instances already running and replaying. 03: there's nothing to replay at all, the new writer plugs into the same shared storage.*

> 💬 *Why do 01 and 02 look alike on an idle database? Because what's left in both cases is mostly failure detection and the DNS update of the endpoint. Under load, 01 has more to recover. And Aurora goes even faster when the client stops waiting for the DNS: RDS Proxy or the AWS Advanced Wrapper drivers ([related ideas](RELATED-DEMO-IDEAS.md#2-aurora-even-faster-with-rds-proxy-or-the-aws-advanced-wrapper)).*

Write the RTOs on the board: these are **your** numbers, measured in front of the class. If one run surprises you, that's a teaching moment too: a failover time is a distribution, not a constant.

### The Read Race (02 and 03, +3 min)
Same idea for the readers: `db007 lag` in the agent of 02 and in the agent of 03, side by side, for a minute. Two architectures, two read-after-write profiles. And a bridge to the future [version 05](RELATED-DEMO-IDEAS.md#future-version-05-aurora-global-database-for-the-rtorpo-module): the same measure, between two Regions.

## Troubleshooting (all versions)

| Symptom | Cause / fix |
|---|---|
| `db007: command not found` | The agent is still installing (2 min after the stack). Log: `sudo tail /var/log/cloud-init-output.log` |
| `db007: command not found`, and the log shows `Killed` right after `dnf install` | Out of memory: `dnf` needs more than the 1 GiB of a `t3.micro` (the templates use a `t3.small`). User data runs only once: repair by hand (add swap, then `sudo bash /var/lib/cloud/instance/scripts/part-001`) or delete and redeploy the version |
| Session Manager: *not connected* | The SSM agent hasn't registered yet: wait 1 minute |
| `db007 run`: *password authentication failed* at start | Rare: the managed secret was being rotated. Run it again |
| The stack fails on the database | Instance class not offered in the Region or the AZ (see each version's README), or quota reached |
| A version fails: *No export named quick-demo-rds-00-vpc-...* | The shared network is missing: deploy with the script, which creates it first |
| Deleting `quick-demo-rds-00-vpc` fails: *Export ... is in use* | A version stack still imports it: delete the versions first ([why](00-vpc-features-bootstrap/README.md#the-catch-exports-bind-the-stacks)) |
| The deploy script fails on the template size | The agent grew too much: the rendered template must stay under 51,200 bytes |

## Cost and Cleanup

- Version 01: a `db.t4g.micro` in Multi-AZ (billed twice) + 20 GB gp3 + a `t3.small` (the agent workstation): a few cents per hour.
- Version 02: **three** `db.c6gd.medium` + io1 storage (100 GB, 1000 IOPS): the most expensive, count tens of cents per hour.
- Version 03: **two** `db.t4g.medium` Aurora + storage and I/O (tiny here).

Check the AWS Pricing Calculator for your Region, deploy just before the demo, delete right after.

```bash
./scripts/cleanup.sh --version all --profile main --region eu-west-1
```
```powershell
.\scripts\cleanup.ps1 -Version all -AwsProfile main -Region eu-west-1
```
No final snapshot is kept (`DeletionPolicy: Delete`). The shared network goes last, and only when no version remains: `--version 01` keeps it if 02 or 03 still run. Deleting by hand in the console? Same order: the versions, then `quick-demo-rds-00-vpc`. The FIS stack of version 04 (`quick-demo-rds-04-fis`) is left alone by the scripts: [delete it on its own](04-chaos-engineering-with-aws-fis/README.md#cost-and-cleanup).
