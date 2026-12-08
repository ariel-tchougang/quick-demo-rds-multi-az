# Future Versions and Related Demo Ideas

*Version française : [RELATED-DEMO-IDEAS.fr.md](RELATED-DEMO-IDEAS.fr.md) - Back to the demo: [README.md](README.md)*

Ideas that came up while building Mission DB007. Each one stays a **quick demo** of its own (15 to 20 minutes max), with a concrete story. Nothing here is built yet, except idea 6, which became [version 04](04-chaos-engineering-with-aws-fis/README.md).

## Future Version 05: Aurora Global Database (for the RTO/RPO module)

**Where it fits:** the part of the course dedicated to RTO and RPO. Versions 01 to 03 survive the loss of a **data center** with RPO = 0. Version 05 answers the next question from DataCorp's CTO: *"And if the whole Region goes down?"*

**What it is:** one primary Region (the writer) and one or more secondary Regions (read-only clusters). Replication happens at the storage level, with a lag typically under a second.

**Two very different operations, which are the heart of the lesson:**

| Operation | When | RPO | RTO |
|---|---|---|---|
| **Switchover** (planned) | maintenance, Region rotation, DR test | 0: the secondaries catch up before the roles swap | minutes |
| **Failover** (unplanned, "allow data loss") | the primary Region is lost | **the replication lag at that moment**: typically about a second, sometimes more | minutes |

**The effect we're after:** for the first time, the DB007 mission report would **not** show RPO = 0. During an unplanned failover under write load, the last writes acknowledged in the old primary Region may not have reached the secondary: the agent lists them as **acknowledged writes lost**. Students *see* what an RPO of "about one second" means, with numbers, and why a switchover and a failover are not the same thing.

**For the RTO/RPO summary table of the course:**

| Mechanism | Protects against | RPO | RTO |
|---|---|---|---|
| Multi-AZ (versions 01 to 03) | loss of a data center | 0 | 30 to 120 s |
| Global Database, switchover | planned Region change | 0 | minutes |
| Global Database, failover | loss of a Region | about a second | minutes |
| Backups and PITR ([idea 4](#4-backup-is-not-high-availability-and-multi-az-replicates-your-mistakes)) | human error, corruption | about 5 minutes | tens of minutes |

**The second measure: replication speed across Regions.** The same `db007 lag` as in versions 02 and 03, but the reader is in **another Region**. Students compare, with the same tool: a few milliseconds between AZs (02, 03), and how much between Regions, hundreds of kilometers apart? AWS announces a Global Database replication lag typically **under one second**: the demo shows it live, under write load.
- **Fair across Regions:** the agent takes the middle of the query that sees the row, which compensates for the network round trip between Regions (tens of milliseconds, e.g. Ireland to Frankfurt). To show it, the report also gives the round trip measured with a `SELECT 1`, so students separate *network distance* from *replication lag*.
- **Compare with AWS:** the `AuroraGlobalDBReplicationLag` metric of the secondary cluster.
- **The link with RPO:** this lag is exactly the data at risk in an unplanned failover. Measure it first with `db007 lag`, then trigger the failover and find it again in the mission report as *acknowledged writes lost*: the two measures tell the same story.

**To design before building:**
- **Endpoints:** check the **global writer endpoint** (one name that follows the primary Region after a switchover or failover) in the Regions used. Otherwise, the agent must reconnect to the endpoint of the new Region.
- **Network:** the agent must reach the cluster of both Regions (one agent per Region, or VPC peering / Transit Gateway).
- **Cost and classes:** two Regions, cross-Region data transfer, and instance classes supported by Global Database (check the list: small burstable classes may not qualify).
- **Agent:** a `global` mode (switchover and failover with the `--allow-data-loss` option, topology of both Regions), and `db007 lag` pointed at the reader of the secondary Region (the round-trip display to add).

## 1. RDS Proxy: its own demo

**Why a separate demo.** The main value of RDS Proxy has nothing to do with Multi-AZ: connection **pooling and multiplexing** (the classic case: hundreds of Lambda invocations that would each open a connection and exhaust `max_connections`), **IAM authentication**, and credentials kept in **Secrets Manager**. Failover is only one facet.

**What it does bring to a failover.** The intuition *"the proxy is just another client of the database endpoint, so the CNAME switch is as transparent for it as for everyone else"* is only partly right:
- The proxy **doesn't wait for the DNS** of the database endpoint: it monitors the instances itself and routes to the new primary as soon as it's ready.
- Clients connect to the **proxy endpoint, which never changes**: no client-side DNS cache can delay them (a real problem with some drivers, JDBC for example).
- It **keeps idle client connections open** during the failover: only the transactions in flight are cut.
- AWS announces failovers **up to 66% faster** with RDS Proxy (RDS and Aurora Multi-AZ). With a Multi-AZ DB cluster, planned operations (minor version upgrades) go down to **about one second** of interruption, because most of the remaining ~35 seconds is DNS propagation.

**Why not in Mission DB007.** The DB007 agent opens a new connection and does a fresh DNS lookup for every write: it already minimizes the DNS gap, so a with/without proxy comparison wouldn't show much. The gain becomes visible with a client that keeps a **pool of long-lived connections**, which is precisely the topic of an RDS Proxy demo.

**Demo sketch (~15 min).**
1. *Connection storm*: a Lambda function invoked massively against a small instance, without the proxy (`too many connections`), then with it (the proxy multiplexes).
2. *Failover with a pooled client*: the same pooled client, failover without then with the proxy. Compare the interruptions.

**Reuse:** the Multi-AZ DB cluster of version 02 or the Aurora cluster of version 03 as the target, the DB007 agent's report as the measuring tool.

## 2. Aurora: even faster with RDS Proxy or the AWS Advanced Wrapper

**Built:** [version 03](03-aurora-postgresql/README.md) shows Aurora's failover with a standard client (around 30 seconds, neck and neck with version 02 in the race).

**Also built:** `db007 lag` measures, in version 03, how long a committed write takes to become readable on the reader (and in version 02 on the readable standbys).

**What remains to show:** once the shared storage removes any catch-up, what's left is the DNS update of the endpoint and the client's reconnection. Two ways to remove it:
- **RDS Proxy** in front of the Aurora cluster (idea 1).
- The **AWS Advanced Wrapper** drivers (JDBC, Python...), which know the cluster topology, detect the failover themselves and connect directly to the new writer, without waiting for the DNS.

**Demo sketch:** version 03 with a second agent going through RDS Proxy (or a wrapper driver), raced against the standard agent on the same failover: same database, same failover, very different RTOs. Lesson: the RTO is also a client-side choice.

## 3. Read Replica Is Not Multi-AZ

**The confusion it clears up:** a read replica is **asynchronous** (RPO > 0: the replica lag), **readable**, promoted **manually**, and can live in another Region. Multi-AZ is synchronous (01), semi-synchronous (02) or quorum-based (03), automatic, and made for availability.

**Demo sketch:** a replica, the `ReplicaLag` metric in CloudWatch under write load, then a manual promotion: the promoted replica becomes a new, independent database, with a new endpoint. Applications must be reconfigured.

## 4. Backup Is Not High Availability (and Multi-AZ Replicates Your Mistakes)

**Story:** an intern runs `DELETE FROM orders;` without a `WHERE`. Multi-AZ replicates the deletion to the standby **synchronously**: high availability doesn't protect against human errors.

**Demo sketch:** point-in-time restore (PITR) to the minute before the mistake. The restore creates a **new instance with a new endpoint**: RTO of tens of minutes, RPO of about 5 minutes (latest restorable time). Each mechanism has its job: Multi-AZ for failures, backups and PITR for mistakes and corruption. Fits the RTO/RPO module next to version 05.

## 5. The Client That Never Comes Back

**Story:** after the failover, the database is back... but one application stays down. It cached the IP of the old primary (DNS cached forever, or a pool that never revalidates its connections).

**Demo sketch:** a deliberately "badly configured" variant of the agent, side by side with the normal agent during a failover: one comes back, the other doesn't until it's restarted. Lesson: the RTO also depends on the client (DNS TTL, timeouts, pool validation), and that's one of the reasons RDS Proxy exists (idea 1). Real case seen on version 02: a COMMIT stuck on the old writer held the client for 90 s while the database was back after 16 s (the agent now has a 3 s write deadline; turning it off would make the "badly configured" variant).

## 6. Chaos Engineering with AWS FIS

**Built:** [version 04](04-chaos-engineering-with-aws-fis/README.md), one experiment template per version, plus the race. Still open: a stop condition on a CloudWatch alarm, for a longer experiment (a series of failovers with `aws:fis:wait`).

**For the CloudOps courses:** trigger the same failover from an **AWS Fault Injection Service** experiment template (RDS actions such as rebooting with forced failover, or failing over a cluster), with a **stop condition** on a CloudWatch alarm. The failover becomes a repeatable, scheduled, audited experiment rather than a manual click. Check which RDS actions FIS supports for each deployment type.

**Reuse:** versions 01 to 03 as targets, the DB007 agent to measure.

## 7. Blue/Green Deployments for Upgrades

**Story:** DataCorp must upgrade PostgreSQL to a new major version without a maintenance window. RDS Blue/Green Deployments prepare a synchronized copy (green), then a **switchover**, typically under a minute, with the same endpoint names.

**Reuse:** the DB007 agent measures the switchover interruption exactly like a failover, and proves that no acknowledged write is lost.
