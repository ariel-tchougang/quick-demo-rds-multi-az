# Version 01: Multi-AZ DB Instance (Primary + Standby)

*Version française : [README.fr.md](README.fr.md) - Overview and the race: [../README.md](../README.md)*

**Duration:** about 12 minutes. **Topology:** one primary in AZ a, one standby in AZ b, synchronous replication at the storage level. The standby is **not readable**: it has no endpoint, it only waits.

## Before Class

```bash
./scripts/deploy.sh --version 01 --profile main --region eu-west-1
```
```powershell
.\scripts\deploy.ps1 -Version 01 -AwsProfile main -Region eu-west-1
```
About 15 minutes (plus about 1 minute the first time: the script first creates the [shared network](../00-vpc-features-bootstrap/README.md)). Open the two links printed at the end: **SessionManagerUrl** (agent shell) and **DatabaseConsoleUrl** (the database in the RDS console).

## The Demo (~12 min)

### 1. Mission briefing (1 min)
RDS console > `quick-demo-db007-standby` > **Configuration** tab: *Multi-AZ: Yes*, and the **secondary zone**.
> 💬 *Two copies of the database in two data centers. Each write is replicated synchronously: the application only gets its confirmation when both copies have it. That's what will give us RPO = 0.*

### 2. Reconnaissance (1 min)
Agent shell (SessionManagerUrl):
```bash
db007 status
```
`PRIMARY` in AZ a, `standby` in AZ b (hidden: no endpoint), and the endpoint resolves to an IP of the AZ a subnet.

### 3. Normal activity (1 min)
```bash
db007 run
```
`UP` lines: 5 writes per second, all acknowledged, primary in AZ a.

### 4. Controlled sabotage (1 min)
RDS console > **Actions** > **Reboot** > tick **Reboot with failover** > **Confirm**.
> 💬 *We simulate the loss of the primary's data center. Nobody touches the application.*

### 5. Turbulence (1 min)
- `DOWN` in red: the writes fail. The counter shows the outage live.
- A blue `DNS` line: the **same endpoint name** now points to an IP in **AZ b**.
> 💬 *RDS promotes the standby, then updates the DNS record of the endpoint. Clients don't change anything: they reconnect to the same name, which now leads elsewhere.*

The rehearsal log (15.8 s outage) reads in three phases, worth showing on screen:

| Phase | Log lines | What happens |
|---|---|---|
| 0 to ~9 s | `Connection timed out`, `connection timeout expired` | The old primary stops answering. The client only finds out when its timeouts expire. |
| +9 s | `DNS ... now -> 10.0.11.x (eu-west-1a), was 10.0.12.x (eu-west-1b)` | RDS switches the endpoint to the standby. |
| 10 to ~15 s | `connection to server at "10.0.11.x" ... server closed` | The client reaches the new IP, but the database is finishing its promotion and still refuses connections. |

> 💬 *The RTO the application sees = detection + DNS switch + promotion. Detection depends on the client: here, the agent has short timeouts and retries every 0.5 s. An application without a connection timeout can stay stuck much longer than the database.*

### 6. Recovery
`BACK ... writes resumed after XX s - new primary ... (AZ b)`. This XX is the RTO: the same measure as in the mission report (first failed write -> first acknowledged write).

### 7. The proof (2 min)
`Ctrl+C`: the **mission report**.
- **RTO**: the measured outage. AWS states 60 to 120 s for this version; rehearsal on 2026-11-23 (eu-west-1, idle database, two failovers a -> b then b -> a): **17 s and 16 s**.
> 💬 *Design your RTO on AWS's 60-120 s, not on today's number: under real load, with transactions to replay, failover takes longer.*
- **RPO: 0 - every acknowledged write survived**: N acknowledged writes, N found.
- **Writes in doubt**: the few writes cut during the failure. Some were committed, some not.
> 💬 *This is the key nuance: RPO = 0 means "no **confirmed** write is lost". A write that never got its confirmation is uncertain by nature: the application must retry it, ideally idempotently.*

### 8. AWS's official timeline (1 min)
```bash
db007 events
```
Or the console: **Logs & events** tab. Compare with the RTO of the report. What the rehearsal gave:

| Time | AWS event | Application side |
|---|---|---|
| 15:51:58 | | first failed write |
| 15:52:00 | *Multi-AZ instance failover started* | |
| 15:52:13 | | `BACK`: writes resumed (15.8 s) |
| 15:52:17 | *DB instance restarted* | |
| 15:52:38 | *The user requested a failover* + *Multi-AZ instance failover completed* | |

AWS counts 38 s, the application was cut off for 15.8 s.
> 💬 *Two clocks, two uses. The agent's 15.8 s is the best case: an idle database, a client with short timeouts that retries every 0.5 s. AWS's 38 s runs from the start of the failover until RDS declares it completed: that's the cautious count, the one to keep when committing to an RTO. And under real load, aim for the documented range: 60 to 120 s.*

### 9. The new order (30 s)
```bash
db007 status
```
`PRIMARY` in **AZ b**, standby (recreated) in **AZ a**.
> 💬 *No failback needed: the roles simply swapped. DataCorp can sleep tight.*

### 10. (Optional) Teaser for the next modules (30 s)
```bash
db007 lag
```
The agent explains that there is nothing to measure: the standby isn't readable.
> 💬 *Here the second copy only waits. Versions 02 and 03 make it work: their standbys serve reads. Next question: how long until a write becomes readable there?*

## Rehearsal Checklist

- [ ] `db007 status` works right after the deployment (the agent installs in about 2 minutes).
- [ ] The console still offers **Reboot with failover** in the Reboot dialog.
- [ ] The `DNS` line shows up during the outage, and the AZ is displayed (not `?`).
- [ ] Your RTO, to quote in class (and for the race).

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| *Reboot with failover* is greyed out | The instance isn't Multi-AZ, or not in the *Available* state |
| No `DOWN` line after the reboot | The reboot was done without the failover option: a plain reboot also cuts, but stays in the same AZ |
| `BACK ... same primary` | Same cause: reboot without failover |

Common issues and cleanup: [../README.md](../README.md#troubleshooting-all-versions).
