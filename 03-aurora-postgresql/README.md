# Version 03: Aurora PostgreSQL (Writer + Reader, Shared Storage)

*Version française : [README.fr.md](README.fr.md) - Overview and the race: [../README.md](../README.md)*

**Duration:** about 12 minutes. **Topology:** one writer and one reader instance in two AZs. The big difference: the **storage belongs to the cluster**, not to the instances. It's replicated 6 times over 3 AZs, and a write is durable as soon as 4 of the 6 copies have it. The instances are only compute: promoting the reader means pointing a new compute at the same, already up-to-date storage.

## Before Class

```bash
./scripts/deploy.sh --version 03 --profile main --region eu-west-1
```
```powershell
.\scripts\deploy.ps1 -Version 03 -AwsProfile main -Region eu-west-1
```
About 15 to 20 minutes (plus about 1 minute the first time: the script first creates the [shared network](../00-vpc-features-bootstrap/README.md)). Open the two links printed at the end: **SessionManagerUrl** (agent shell) and **DatabaseConsoleUrl** (the Aurora cluster in the RDS console).

## The Demo (~12 min)

### 1. Mission briefing (1 min)
RDS console > `quick-demo-db007-aurora`: one **Writer instance** and one **Reader instance**, in two AZs. **Connectivity & security** tab: a **writer endpoint** (the cluster endpoint) and a **reader endpoint**.
> 💬 *With Aurora, the data doesn't live in the instances: it lives in a storage layer shared by the cluster, 6 copies over 3 AZs. A commit is confirmed when 4 copies have it, so we keep RPO = 0. The reader has nothing to catch up: it already reads the same storage.*

### 2. Reconnaissance (1 min)
```bash
db007 status
```
`WRITER` in one AZ, `reader` in the other. The writer endpoint resolves to an IP of the writer's AZ.

### 3. Normal activity (1 min)
```bash
db007 run
```

### 4. Controlled sabotage (1 min)
RDS console > select the **cluster** (not an instance) > **Actions** > **Failover** > **Confirm**.

### 5. Turbulence, short
`DOWN`, then the `DNS` line: the cluster endpoint now points to the former reader.

### 6. Recovery
`BACK ... writes resumed after XX s - new primary ...`: typically around **30 seconds** or less.
> 💬 *Most of what remains is the DNS update of the endpoint and the client's reconnection. That's why Aurora goes down to a few seconds with RDS Proxy or with the AWS Advanced Wrapper drivers, which know the cluster topology and don't wait for the DNS (see [the related ideas](../RELATED-DEMO-IDEAS.md#2-aurora-even-faster-with-rds-proxy-or-the-aws-advanced-wrapper)).*

### 7. The proof (2 min)
`Ctrl+C`: same mission report as the other versions, same **RPO = 0**, and the **RTO** to compare. Same nuance about the *writes in doubt*.

### 8. AWS's official timeline (1 min)
```bash
db007 events
```
Or the console: **Logs & events**: the failover events of the cluster and of its instances.

### 9. The new order (30 s)
```bash
db007 status
```
The former reader is now the `WRITER`; the former writer came back as a reader.

### 10. Bonus: how fast do the readers see a write? (3 min)
```bash
db007 lag
```
One write per second on the writer. For each reader, the agent shows the time until the committed row becomes **readable** there, and whether a read issued **immediately** after the COMMIT missed it (`stale`). `Ctrl+C`: median, p95 and max per reader.

How it measures: one single clock, the agent's. It writes on the writer, then polls each reader through **its own instance endpoint** (the reader endpoint would pick one at random) until the row shows up. No comparison between the clocks of two servers.

> **The effect we're after:** *durable is not readable.* The storage is shared, so there is no data to copy, but the reader must still apply the change to its own memory cache before it can serve it.
> 💬 *Expect a few milliseconds (AWS announces a replica lag typically well under 100 ms; measure yours in rehearsal). It's tiny, but it's not zero: an application that must read what it just wrote reads it **on the writer endpoint**. The readers serve reads that tolerate a few milliseconds of delay: dashboards, searches, reports.*

Compare with AWS's own figure: RDS console > a reader instance > **Monitoring** > `AuroraReplicaLag`.

## Rehearsal Checklist

- [ ] The stack creates without error (default Aurora PostgreSQL version, `db.t4g.medium`).
- [ ] The console offers **Actions > Failover** on the cluster.
- [ ] Your RTO, to compare with versions 01 and 02.
- [ ] `db007 lag`: your read-after-write figures, to compare with version 02.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| The stack fails on an instance: class not supported | Pick another class (`DBInstanceClass` parameter: `db.t3.medium`, `db.r6g.large`...) |
| *Failover* isn't in the Actions menu | You selected an instance: select the cluster line |
| `db007 status` shows 2 readers and no writer | Right in the middle of a failover: run it again a few seconds later |

Common issues and cleanup: [../README.md](../README.md#troubleshooting-all-versions).
