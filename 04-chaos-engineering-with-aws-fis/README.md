# Version 04: Chaos Engineering with AWS FIS

*Version française : [README.fr.md](README.fr.md) - Overview and the versions: [../README.md](../README.md)*

**Story:** DataCorp's CTO saw the failover. Now the compliance team has a question: *"Fine, you clicked a button once. Can you run the same test every month, the same way, with an audit trail?"* DB007 turns the failover into an **experiment**: an AWS Fault Injection Service (FIS) template, versioned in CloudFormation, started in one click, logged, and visible in CloudTrail.

**Format:** 50/50. CloudFormation creates the experiment templates before class. In class: the FIS console to start them, the agent shell to measure. [The appendix](#appendix-building-a-template-by-hand-in-the-console) shows how to build a template by hand, live, in the console.

**Duration:** about 12 minutes for one version, +3 minutes for the race. **Prerequisite:** the version(s) you target, deployed as usual (01, 02, 03 or `all`).

## An Experiment in Three Acts

Every template follows the classic shape of a chaos experiment: **check the steady state, inject the fault, verify the outcome.** Three actions in a row (*Start after*):

| Action | What it does | Lasts |
|---|---|---|
| `CheckXX` | Runbook `PreFailoverCheck`: is the database ready to fail over? Available, Multi-AZ, and no instance still rebuilding after a previous failover. Notes the writer (01: the AZ of the primary) in Parameter Store. **Not ready: the experiment stops here, before any failover.** | a few seconds |
| `FailoverXX` | The failover itself. A native FIS action makes **one API call** and finishes as soon as RDS **accepts** the request | a few seconds |
| `WaitXX` | Runbook `PostFailoverWait`: waits until the writer (01: the AZ) is **different** from the one noted by `CheckXX`, and the database is available again. Up to 27 minutes | the real failover |

**Why three acts?** Without `WaitXX`, the experiment says `Completed` when RDS has merely *accepted* the request: seen in rehearsal, an experiment `Completed` at 12:35 for a failover done at 12:42. Without `CheckXX`, nothing says *why* RDS waited (the former writer was still being rebuilt). FIS actions can't pass data to each other: **Parameter Store** (`/db007/fis/0X/before`) is their shared memory.

## What the Stack Creates

| Experiment template (tag `Name`) | The `FailoverXX` action | Target |
|---|---|---|
| `DB007-01-reboot-with-failover` | `aws:rds:reboot-db-instances`, `forceFailover = true` | the instance `quick-demo-db007-standby` |
| `DB007-02-native-failover` | `aws:rds:failover-db-cluster` | the Multi-AZ DB cluster `quick-demo-db007-cluster` |
| `DB007-02-ssm-failover` | `aws:ssm:start-automation-execution`, runbook `Failover` | the same cluster, through the RDS API |
| `DB007-03-aurora-failover` | `aws:rds:failover-db-cluster` | the Aurora cluster `quick-demo-db007-aurora` |
| `DB007-race-02-native` (or `-ssm`) | the three failovers above, **at the same second** | the three databases |

Plus:
- three **runbooks** (Systems Manager Automation): `PreFailoverCheck`, `PostFailoverWait`, and `Failover` for `02-ssm`;
- their **role**: read the databases, fail over `quick-demo-db007-cluster` only, read and write `/db007/fis/*`;
- the **experiment role**, assumed by FIS: AWS managed policy `AWSFaultInjectionSimulatorRDSAccess`, plus starting the runbooks and delivering the logs;
- three **parameters** `/db007/fis/01/before`, `02`, `03`;
- the log group `/aws/fis/quick-demo-db007` (7 days).

The stack is **independent**: it imports nothing and names its targets by ARN (the identifiers of 01, 02 and 03 are fixed). Create it before or after the versions. A template whose database doesn't exist fails at its first action, nothing else breaks.

> **Why two templates for 02?** The documentation describes `aws:rds:failover-db-cluster` for **Aurora** clusters. Version 02 is a **Multi-AZ DB cluster** (RDS for PostgreSQL, not Aurora). **Tested in eu-west-1 (December 2026): the native action works on it too.** Experiment `02-ssm` stays as plan B, and as a lesson: FIS starts a Systems Manager Automation runbook that calls the RDS API `FailoverDBCluster`. That's how you extend FIS to any API it has no action for.

## Before Class

The version(s) first (15 to 25 minutes), as usual:
```bash
./scripts/deploy.sh --version 01 --profile main --region eu-west-1      # or 02, 03, all
```
Then the FIS stack (about 1 minute):
```bash
aws cloudformation deploy --template-file 04-chaos-engineering-with-aws-fis/template.yaml \
  --stack-name quick-demo-rds-04-fis --capabilities CAPABILITY_IAM --profile main --region eu-west-1
aws cloudformation describe-stacks --stack-name quick-demo-rds-04-fis --profile main --region eu-west-1 \
  --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" --output text
```
```powershell
aws cloudformation deploy --template-file 04-chaos-engineering-with-aws-fis/template.yaml --stack-name quick-demo-rds-04-fis --capabilities CAPABILITY_IAM --profile main --region eu-west-1
aws cloudformation describe-stacks --stack-name quick-demo-rds-04-fis --profile main --region eu-west-1 --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" --output text
```
The outputs give a ready-made `aws fis start-experiment` command per template (`Start01`, `Start02Native`, `Start02Ssm`, `Start03`, `StartRace`), in case you prefer the command line to the console.

## The Demo (~12 min, one version)

The example uses version 01. For 02 and 03, only the template changes ([table above](#what-the-stack-creates)).

### 1. Mission briefing: the experiment, read aloud (2 min)
FIS console > **Experiment templates** > `DB007-01-reboot-with-failover`. Walk through the tabs:
- **Actions:** `Check01`, then `Failover01` (*Start after* `Check01`), then `Wait01` (*Start after* `Failover01`). The failover is `aws:rds:reboot-db-instances` with `forceFailover = true`: exactly the *Reboot with failover* of the console, written down.
- **Targets:** the ARN of `quick-demo-db007-standby`, resource type `aws:rds:db`.
- **Service access:** the experiment role. FIS acts **with this role**, not with your identity.
- **Stop conditions:** none (why: [below](#why-no-stop-condition)).
- **Logs:** the log group `/aws/fis/quick-demo-db007`.

> 💬 *Last time I broke the primary with a click. A click can't be reviewed, repeated identically, or scheduled. This template is code: it sits in Git, goes through a review, and runs the same way every time. And it checks before it breaks, then checks it really broke.*

### 2. Normal activity (1 min)
In the agent (SessionManagerUrl of the version):
```bash
db007 run
```

### 3. Controlled sabotage, by the experiment (30 s)
FIS console > the template > **Start experiment** > confirm. Or the `Start01` command of the outputs in CloudShell.

In the experiment, the **Actions** tab: `Check01` completes in a few seconds, `Failover01` too (request accepted), then `Wait01` stays `Running` while RDS does the job.

### 4. Turbulence and recovery
Same show as with the manual click: `DOWN`, the `DNS` line, then `BACK ... writes resumed after XX s`. A few seconds later, `Wait01` completes, then the experiment: `Completed` now means **failover done**.
> 💬 *The database doesn't know who pulled the trigger. The failover is the same, so the RTO is the same as your manual runs.*

### 5. The proof (2 min)
`Ctrl+C`: the mission report, RPO = 0 and the RTO. Then `db007 events`: the same RDS events as a manual failover.

### 6. The audit trail (2 min), what the click didn't give you
- **FIS console > Experiments** > your experiment, **Timeline** tab: three bars in a row, a short check, a short request, a long wait.
- **Systems Manager > Automation**: the executions of `PreFailoverCheck` and `PostFailoverWait`, with what they found (output `Before`, then `Before` / `After`).
- **CloudWatch > Log groups > `/aws/fis/quick-demo-db007`**: the experiment as JSON records (start, target resolved, each action's start and end).
- **CloudTrail > Event history**, event name `RebootDBInstance` (or `FailoverDBCluster`): the caller is the **experiment role**, not a person.

> 💬 *Three answers to the auditor: who (the role, started by whom), what (the template, versioned), when (the logs). That's the difference between breaking something and running an experiment.*

## Version 02: Native Action, Then the Runbook

1. In the 02 agent: `db007 run`. Start **`DB007-02-native-failover`**: `Completed`, and a `BACK` line in the agent. The native action works on a Multi-AZ DB cluster, even though the documentation only mentions Aurora.
2. **Start it again right away**: `Check02` **fails** within seconds, with a message such as *quick-demo-db007-cluster-instance-3 is still recovering from the previous failover*. No failover was requested.
   - After a failover, RDS rebuilds the former writer as a reader for about **10 to 15 minutes** (`db007 events`: *Recovery of the DB instance has started*, then *... is complete*). A failover requested in that window is accepted, then **deferred** until the cluster is healthy again: seen in rehearsal, requested at 12:35, done at 12:42. `Check02` refuses it instead, with the reason.
   > 💬 *A good experiment doesn't break a system that is already recovering: it would measure the recovery, not the failover.*
3. Once `db007 events` shows *Recovery of the DB instance is complete*, start **`DB007-02-ssm-failover`** (the failover goes back the other way). The middle action is now a runbook that calls the RDS API `FailoverDBCluster`: show it in **Systems Manager > Automation**.

> 💬 *FIS doesn't have an action for everything. A runbook extends it to any AWS API: if you can script it, you can inject it. Here, the check and the observer are runbooks too.*

## The Race (+3 min)

Requires `--version all` (the three databases) and the FIS stack.

1. One Session Manager tab per agent (01, 02, 03), side by side. In each: `db007 run`.
2. Start **`DB007-race-02-native`** (or `-ssm`). The three checks run together; **each failover waits for all three checks**, so the three failovers start **in the same second**. If one database isn't ready, the race doesn't start at all: a fair start or none.
3. Watch the `BACK` lines arrive, then `Ctrl+C` everywhere: three reports, three RTOs.
4. The **Timeline** of the experiment: the three `WaitXX` bars end at different times. The race result is also written in the experiment.

The race template uses the 02 method of the `Race02Method` parameter: `native` by default, `ssm` to race with the runbook (`--parameter-overrides Race02Method=ssm` on the stack deploy).

## Why No Stop Condition?

A stop condition is a CloudWatch alarm watched **during** the experiment: if it goes off, FIS stops the actions still running. Here the fault is a single API call, and a failover can't be stopped halfway: there's nothing to stop. The guard of this experiment sits **before** the fault: the `CheckXX` action. Stop conditions matter for **long** faults: CPU stress for 10 minutes, network disruption, a series of failovers with `aws:fis:wait` between them. That's where the classic guard goes: *"stop if the error rate of the application goes above X"*.

> 💬 *In production, the question isn't "can I break it?" but "how do I stop in time if it goes worse than planned?". The check is the safety inspection, the stop condition is the emergency brake.*

## Rehearsal Checklist

- [ ] The FIS stack deploys, and the outputs show the 5 commands.
- [ ] `01`: three actions `Completed`, and your RTO matches your manual runs.
- [ ] `02-native`: `Completed`. Started again right away: `Check02` fails with the *still recovering* message.
- [ ] `02-ssm`, once the recovery is complete: `Completed`.
- [ ] `03`: `Completed`.
- [ ] Systems Manager > Automation: the outputs `Before` / `After` of the runbooks.
- [ ] The log group `/aws/fis/quick-demo-db007` receives the records of each experiment.
- [ ] CloudTrail: find the failover event and its caller (allow a few minutes for it to show up).
- [ ] The race, with all three databases ready.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `CheckXX` fails: *still recovering from the previous failover* | Expected right after a failover (mostly 02): wait for *Recovery of the DB instance is complete* in `db007 events`, about 10 to 15 minutes |
| `CheckXX` fails: *... is not available* / *wait until every instance is available* | The database is busy (failover, reboot, modification in progress): wait, then start again |
| The experiment fails at `Failover01` or `Failover03`: *target resolution* / no target found | The targeted version isn't deployed (or is being deleted). The race needs all three |
| `WaitXX` fails: *no failover seen* (after 27 minutes) | RDS never carried out the failover: look at `db007 events` and the RDS console. The writer noted before is in Parameter Store (`/db007/fis/0X/before`) |
| `02-native` fails | The action is documented for Aurora only, and worked on 02 in December 2026. If AWS changes that: use `02-ssm`, and `Race02Method=ssm` |
| A runbook action fails: *AccessDenied* | The roles of the stack were changed: redeploy the stack. The detail is in the Automation execution (Systems Manager > Automation) |
| No records in the log group | Log delivery takes a moment: wait 1 minute. If still nothing, check the `DeliverExperimentLogs` statement of the experiment role |
| *Start experiment* is refused (permissions) | Your own identity needs `fis:StartExperiment` and `iam:PassRole` on the experiment role |

## Cost and Cleanup

FIS bills **per action-minute** (check the AWS FIS pricing page for your Region): the `WaitXX` action lasts as long as the failover, so a few cents per experiment. The runbook steps are within the Systems Manager Automation free tier for this use. The templates, roles, runbooks and parameters cost nothing while idle.

The version cleanup scripts don't touch this stack. Delete it on its own:
```bash
aws cloudformation delete-stack --stack-name quick-demo-rds-04-fis --profile main --region eu-west-1
```
The log group and the parameters go with it. The experiments already run stay listed in the FIS console (history), at no cost.

## Appendix: Building a Template by Hand in the Console

To show live how a template is made, start with the **failover alone**, then add the check and the observer. The stack has already created the roles, the runbooks, the parameters and the log group: reuse them (see the stack outputs).

FIS console > **Experiment templates** > **Create experiment template**:

1. **Template details:** a description (e.g. *DB007 01 by hand*) and a name. Account targeting: this account.
2. **Actions and targets:**
   - **Add action:** a name (letters, digits, hyphens, underscores, e.g. `Failover01`), the **action type**, its **parameters**, *Start after* if needed, then **Save**. For an RDS action, FIS creates a target for it.
   - **Edit the target:** resource type, method **Resource IDs**, then pick the database. Selection mode: all. **Save**.
   - Experiment options: empty target resolution mode **Fail**.
3. **Service access:** **Use an existing IAM role** > the `ExperimentRoleArn` of the stack.
4. **Optional settings:** stop conditions: none. **Logs:** CloudWatch Logs > `/aws/fis/quick-demo-db007`. Tags: `Name` = a name to find it in the list.
5. **Review and create:** confirm.

The failover action, per template:

| Template | Action type | Parameters | Target (resource type > resource) |
|---|---|---|---|
| 01 | `aws:rds:reboot-db-instances` | `forceFailover` = `true` | `aws:rds:db` > `quick-demo-db007-standby` |
| 02 native | `aws:rds:failover-db-cluster` | none | `aws:rds:cluster` > `quick-demo-db007-cluster` |
| 02 ssm | `aws:ssm:start-automation-execution` | `documentArn` = `arn:aws:ssm:REGION:ACCOUNT:document/<FailoverRunbook>`; `documentParameters` = `{"AutomationAssumeRole": "<RunbookRoleArn>", "DBClusterIdentifier": "quick-demo-db007-cluster"}`; `maxDuration` = 5 minutes | none |
| 03 | `aws:rds:failover-db-cluster` | none | `aws:rds:cluster` > `quick-demo-db007-aurora` |

The check and the observer (same action type for both: `aws:ssm:start-automation-execution`, no target):

| Action | *Start after* | `documentArn` | `maxDuration` |
|---|---|---|---|
| `Check01` | none | `arn:aws:ssm:REGION:ACCOUNT:document/<PreFailoverCheckRunbook>` | 5 minutes |
| `Wait01` | `Failover01` | `arn:aws:ssm:REGION:ACCOUNT:document/<PostFailoverWaitRunbook>` | 30 minutes |

Both take the same `documentParameters` (for 01): `{"AutomationAssumeRole": "<RunbookRoleArn>", "ResourceType": "instance", "ResourceId": "quick-demo-db007-standby", "ParameterName": "/db007/fis/01/before"}`. For a cluster: `"ResourceType": "cluster"`, its identifier, and the parameter of its version. Then set *Start after* `Check01` on `Failover01`.

> 💬 *Five console screens, or 30 lines of YAML in Git. Both make the same template: the console to understand it, the code to repeat it.*
