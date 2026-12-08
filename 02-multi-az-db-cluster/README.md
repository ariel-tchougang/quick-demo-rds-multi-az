# Version 02: Multi-AZ DB Cluster (Writer + 2 Readable Standbys)

*Version française : [README.fr.md](README.fr.md) - Overview and the race: [../README.md](../README.md)*

**Duration:** about 12 minutes. **Topology:** one writer and two reader instances, each in its own AZ (3 AZs). Replication is **semi-synchronous**: a commit is only acknowledged once at least one reader has it. The goal here: compare the **failover speed** with version 01.

## Before Class

```bash
./scripts/deploy.sh --version 02 --profile main --region eu-west-1
```
```powershell
.\scripts\deploy.ps1 -Version 02 -AwsProfile main -Region eu-west-1
```
About 20 to 25 minutes (plus about 1 minute the first time: the script first creates the [shared network](../00-vpc-features-bootstrap/README.md)). Open the two links printed at the end: **SessionManagerUrl** (agent shell) and **DatabaseConsoleUrl** (the DB cluster in the RDS console).

Instance class: Multi-AZ DB clusters only accept some classes (with local NVMe storage, the "d"). Check the Region before class:
```bash
aws rds describe-orderable-db-instance-options --engine postgres --db-instance-class db.c6gd.medium \
  --query "OrderableDBInstanceOptions[?SupportsClusters].[EngineVersion,AvailabilityZones[].Name]" --output text
```
If nothing comes back, deploy with another class (`DBClusterInstanceClass` parameter of the template).

## The Demo (~12 min)

### 1. Mission briefing (1 min)
RDS console > `quick-demo-db007-cluster`: **three instances**, one **Writer** and two **Readers**, in three different AZs. **Connectivity & security** tab: a **writer endpoint** and a **reader endpoint**.
> 💬 *Here the standbys aren't asleep: they are PostgreSQL instances already running, replaying every change, and they can even serve reads. A commit waits for at least one of them: RPO = 0 again.*

### 2. Reconnaissance (1 min)
```bash
db007 status
```
`WRITER` in one AZ, two `reader` in the two others. The writer endpoint resolves to an IP of the writer's AZ.

### 3. Normal activity (1 min)
```bash
db007 run
```

### 4. Controlled sabotage (1 min)
RDS console > select the **DB cluster** (not an instance) > **Actions** > **Failover** > **Confirm**.

### 5. Turbulence, shorter (under a minute)
`DOWN`, then the `DNS` line: the writer endpoint now points to the former reader.

### 6. Recovery
`BACK ... writes resumed after XX s - new primary ...`: typically **under 35 seconds**.
> 💬 *Why faster? No crash recovery: the promoted reader was already running and up to date. What's left is mostly the DNS update of the endpoint.*

> **Field note: the client matters too.** In rehearsal, a write sent to the old writer just before the failover got stuck at COMMIT: with semi-synchronous replication, the COMMIT waits for a reader, and that reader was being promoted. The DNS had switched after 16 s, but the client waited 90 s, until the old writer closed the connection. `statement_timeout` doesn't cover that wait. The agent now gives up on a write after 3 s (the line `no answer after 3s, connection abandoned`), and counts it *in doubt*.
> 💬 *The database was back after 16 seconds. An application without a client-side timeout would have been down for 90. The RTO is also written in your client's configuration.*

### 7. The proof (2 min)
`Ctrl+C`: same mission report as version 01, same **RPO = 0**, a shorter **RTO**. Same nuance about the *writes in doubt*.

### 8. AWS's official timeline (1 min)
```bash
db007 events
```
Or the console: **Logs & events**. The cluster events (failover started, completed) and those of the instances.

### 9. The new order (30 s)
```bash
db007 status
```
A former reader is now the `WRITER`. The former writer has become a reader.

### 10. Bonus: how fast do the readers see a write? (3 min)
```bash
db007 lag
```
One write per second on the writer. For each reader, the agent shows the time until the committed row becomes **readable** there, and whether a read issued **immediately** after the COMMIT missed it (`stale`). `Ctrl+C`: median, p95 and max per reader.

How it measures: one single clock, the agent's. It writes on the writer, then polls each reader through **its own instance endpoint** (the reader endpoint would pick one at random) until the row shows up. No comparison between the clocks of two servers.

> **The effect we're after:** *durable is not readable.* Semi-synchronous replication guarantees that at least one reader has **received** the change before the COMMIT returns, not that it has already **replayed** it, which is what makes it readable.
> 💬 *Expect a few milliseconds (to measure in rehearsal). It's tiny, but it's not zero: an application that must read what it just wrote reads it **on the writer endpoint**. The readers serve reads that tolerate a few milliseconds of delay: dashboards, searches, reports.*

Compare with AWS's own figure: RDS console > a reader instance > **Monitoring** > `ReplicaLag`.

## Rehearsal Checklist

- [ ] The instance class is offered in your Region (command above), and the stack creates without error.
- [ ] Storage: the template uses io1 (100 GB, 1000 IOPS), the documented safe configuration. To lower the cost, try gp3 in rehearsal (for example `StorageType=gp3 AllocatedStorage=400 Iops=12000`).
- [ ] The console offers **Actions > Failover** on the cluster.
- [ ] Your RTO, to compare with version 01.
- [ ] `db007 lag`: your read-after-write figures, to compare with version 03.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| The stack fails: instance class not supported | Pick a class returned by the command above (`DBClusterInstanceClass` parameter) |
| The stack fails: storage or IOPS | Keep the defaults (io1 / 100 / 1000) |
| *Failover* isn't in the Actions menu | You selected an instance: select the DB cluster line |

Common issues and cleanup: [../README.md](../README.md#troubleshooting-all-versions).
