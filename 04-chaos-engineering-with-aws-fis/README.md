# Version 04: Chaos Engineering with AWS FIS

*Version française : [README.fr.md](README.fr.md) - Overview and the versions: [../README.md](../README.md)*

**Story:** DataCorp's CTO saw the failover. Now the compliance team has a question: *"Fine, you clicked a button once. Can you run the same test every month, the same way, with an audit trail?"* DB007 turns the failover into an **experiment**: an AWS Fault Injection Service (FIS) template, versioned in CloudFormation, started in one click, logged, and visible in CloudTrail.

**Format:** 50/50. CloudFormation creates the experiment templates before class. In class: the FIS console to start them, the agent shell to measure. [The appendix](#appendix-building-a-template-by-hand-in-the-console) shows how to build the same templates by hand, live, in the console.

**Duration:** about 12 minutes for one version, +3 minutes for the race. **Prerequisite:** the version(s) you target, deployed as usual (01, 02, 03 or `all`).

## What the Stack Creates

| Experiment template (tag `Name`) | FIS action | Target |
|---|---|---|
| `DB007-01-reboot-with-failover` | `aws:rds:reboot-db-instances`, `forceFailover = true` | the instance `quick-demo-db007-standby` |
| `DB007-02-native-failover` | `aws:rds:failover-db-cluster` | the Multi-AZ DB cluster `quick-demo-db007-cluster` |
| `DB007-02-ssm-failover` | `aws:ssm:start-automation-execution` | the same cluster, through a runbook (plan B) |
| `DB007-03-aurora-failover` | `aws:rds:failover-db-cluster` | the Aurora cluster `quick-demo-db007-aurora` |
| `DB007-race-02-native` (or `-ssm`) | the three actions above, **in parallel** | the three databases |

Plus: the **experiment role** (assumed by FIS, AWS managed policy `AWSFaultInjectionSimulatorRDSAccess` + the runbook and the logs), the **runbook** of plan B with its own role (it may only fail over `quick-demo-db007-cluster`), and the log group `/aws/fis/quick-demo-db007` (7 days).

The stack is **independent**: it imports nothing and names its targets by ARN (the identifiers of 01, 02 and 03 are fixed). Create it before or after the versions. A template whose database doesn't exist simply fails at start (*target resolution*), nothing else breaks.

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
- **Actions:** `aws:rds:reboot-db-instances`, parameter `forceFailover = true`: exactly the *Reboot with failover* of the console, written down.
- **Targets:** the ARN of `quick-demo-db007-standby`, resource type `aws:rds:db`.
- **Service access:** the experiment role. FIS acts **with this role**, not with your identity.
- **Stop conditions:** none (why: [below](#why-no-stop-condition)).
- **Logs:** the log group `/aws/fis/quick-demo-db007`.

> 💬 *Last time I broke the primary with a click. A click can't be reviewed, repeated identically, or scheduled. This template is code: it sits in Git, goes through a review, and runs the same way every time.*

### 2. Normal activity (1 min)
In the agent (SessionManagerUrl of the version):
```bash
db007 run
```

### 3. Controlled sabotage, by the experiment (30 s)
FIS console > the template > **Start experiment** > confirm. Or the `Start01` command of the outputs in CloudShell.

The experiment goes through `Initiating`, `Running`, then `Completed`, within seconds.

> **`Completed` means "request accepted", not "failover done".** The RDS actions of FIS (`reboot-db-instances`, `failover-db-cluster`) make one API call and finish: RDS carries out the failover afterwards, on its own schedule. The `DOWN` line usually follows within seconds, sometimes much later (see version 02 below). Only the runbook of `02-ssm` waits for the cluster to be `available` again.

### 4. Turbulence and recovery
Same show as with the manual click: `DOWN`, the `DNS` line, then `BACK ... writes resumed after XX s`.
> 💬 *The database doesn't know who pulled the trigger. The failover is the same, so the RTO is the same as your manual runs.*

### 5. The proof (2 min)
`Ctrl+C`: the mission report, RPO = 0 and the RTO. Then `db007 events`: the same RDS events as a manual failover.

### 6. The audit trail (2 min), what the click didn't give you
- **FIS console > Experiments** > your experiment: state, start and end time, **Timeline** tab (the action as a bar).
- **CloudWatch > Log groups > `/aws/fis/quick-demo-db007`**: the experiment as JSON records (start, target resolved, action start and end).
- **CloudTrail > Event history**, event name `RebootDBInstance` (or `FailoverDBCluster`): the caller is the **experiment role**, not a person.

> 💬 *Three answers to the auditor: who (the role, started by whom), what (the template, versioned), when (the logs). That's the difference between breaking something and running an experiment.*

## Version 02: Native Action, Then the Runbook

1. In the 02 agent: `db007 run`. Start **`DB007-02-native-failover`**.
2. `Completed`, and a `BACK` line in the agent: the native action works on a Multi-AZ DB cluster, even though the documentation only mentions Aurora.
   - **One failover at a time.** After a failover, RDS rebuilds the former writer as a reader for about **10 to 15 minutes** (`db007 events`: *Recovery of the DB instance has started*, then *... is complete*). A failover requested in that window is accepted (the experiment says `Completed`), then **deferred** until the cluster is healthy again. Seen in rehearsal: experiment at 12:35, failover at 12:42, right after *Recovery of the DB instance is complete*. Wait for that event before the next experiment.
3. Then start **`DB007-02-ssm-failover`** (the failover goes back the other way). The path is longer: FIS > Systems Manager Automation > RDS API. Show **Systems Manager > Automation** > the execution: three steps, `Failover`, `LetItStart` (15 s), `WaitUntilAvailable`. The FIS action stays `Running` until the cluster is `available` again: in the **Timeline**, the bar shows the length of the whole failover, not only the API call.

> 💬 *FIS doesn't have an action for everything. A runbook extends it to any AWS API: if you can script it, you can inject it.*

## The Race (+3 min)

Requires `--version all` (the three databases) and the FIS stack.

1. One Session Manager tab per agent (01, 02, 03), side by side. In each: `db007 run`.
2. Start **`DB007-race-02-native`** (or `-ssm`): **one click, three failovers in the same second**. No more fair start depending on three humans confirming three dialogs.
3. Watch the `BACK` lines arrive, then `Ctrl+C` everywhere: three reports, three RTOs.
4. The **Timeline** of the experiment: three bars in parallel.

The race template uses the 02 method of the `Race02Method` parameter: `native` by default, `ssm` to race with the runbook (`--parameter-overrides Race02Method=ssm` on the stack deploy).

## Why No Stop Condition?

A stop condition is a CloudWatch alarm watched **during** the experiment: if it goes off, FIS stops the actions still running. Here each action is a single API call, and a failover can't be stopped halfway: there's nothing to stop. Stop conditions matter for **long** faults: CPU stress for 10 minutes, network disruption, a series of failovers with `aws:fis:wait` between them. That's where the classic guard goes: *"stop if the error rate of the application goes above X"*.

> 💬 *In production, the question isn't "can I break it?" but "how do I stop in time if it goes worse than planned?". The stop condition is the emergency brake.*

## Rehearsal Checklist

- [ ] The FIS stack deploys, and the outputs show the 5 commands.
- [ ] `01`: experiment `Completed`, and your RTO matches your manual runs.
- [ ] `02-native`: experiment `Completed`.
- [ ] `02-ssm`: `Completed`; the Automation execution shows its 3 steps.
- [ ] `03`: experiment `Completed`.
- [ ] The log group `/aws/fis/quick-demo-db007` receives the records of each experiment.
- [ ] CloudTrail: find the failover event and its caller (allow a few minutes for it to show up).
- [ ] The race.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| The experiment fails right away: *target resolution* / no target found | The targeted version isn't deployed (or is being deleted). The race needs all three |
| The experiment is `Completed` but the agent stays `UP` for minutes | Normal on 02 right after another failover: RDS defers it until the former writer has recovered (`db007 events`). To check the request went out: CloudTrail > `FailoverDBCluster`, caller = the experiment role |
| `02-native` fails | The action is documented for Aurora only, and worked on 02 in December 2026. If AWS changes that: use `02-ssm`, and `Race02Method=ssm` |
| `02-ssm` fails: *AccessDenied* on `iam:PassRole` or `ssm:StartAutomationExecution` | The experiment role of the stack was changed: redeploy the stack |
| `02-ssm` fails in the runbook (Automation console) | Open the failed step: usually the cluster wasn't `available` when the experiment started (failover already in progress) |
| No records in the log group | Log delivery takes a moment: wait 1 minute. If still nothing, check the `DeliverExperimentLogs` statement of the experiment role |
| *Start experiment* is refused (permissions) | Your own identity needs `fis:StartExperiment` and `iam:PassRole` on the experiment role |

## Cost and Cleanup

FIS bills **per action-minute** (check the AWS FIS pricing page for your Region): a few cents per experiment. The runbook steps are within the Systems Manager Automation free tier for this use. The templates, the roles and the runbook cost nothing while idle.

The version cleanup scripts don't touch this stack. Delete it on its own:
```bash
aws cloudformation delete-stack --stack-name quick-demo-rds-04-fis --profile main --region eu-west-1
```
The log group goes with it. The experiments already run stay listed in the FIS console (history), at no cost.

## Appendix: Building a Template by Hand in the Console

To show live how a template is made. The stack has already created the role, the runbook and the log group: reuse them (see the outputs `ExperimentRoleArn`, `RunbookName`, `RunbookRoleArn`, `ExperimentLogGroup`).

FIS console > **Experiment templates** > **Create experiment template**:

1. **Template details:** a description (e.g. *DB007 01 by hand*) and a name. Account targeting: this account.
2. **Actions and targets:**
   - **Add action:** a name (letters, digits, hyphens, underscores, e.g. `Failover01`), the **action type**, its **parameters**, then **Save**. FIS creates a target for it.
   - **Edit the target:** resource type, method **Resource IDs**, then pick the database. Selection mode: all. **Save**.
   - Experiment options: empty target resolution mode **Fail**.
3. **Service access:** **Use an existing IAM role** > the `ExperimentRoleArn` of the stack.
4. **Optional settings:** stop conditions: none. **Logs:** CloudWatch Logs > `/aws/fis/quick-demo-db007`. Tags: `Name` = a name to find it in the list.
5. **Review and create:** confirm.

The values, per template:

| Template | Action type | Parameters | Target (resource type > resource) |
|---|---|---|---|
| 01 | `aws:rds:reboot-db-instances` | `forceFailover` = `true` | `aws:rds:db` > `quick-demo-db007-standby` |
| 02 native | `aws:rds:failover-db-cluster` | none | `aws:rds:cluster` > `quick-demo-db007-cluster` |
| 02 ssm | `aws:ssm:start-automation-execution` | `documentArn` = `arn:aws:ssm:REGION:ACCOUNT:document/<RunbookName>`; `documentParameters` = `{"DBClusterIdentifier": "quick-demo-db007-cluster", "AutomationAssumeRole": "<RunbookRoleArn>"}`; `maxDuration` = 15 minutes | none |
| 03 | `aws:rds:failover-db-cluster` | none | `aws:rds:cluster` > `quick-demo-db007-aurora` |
| Race | the three actions above, **without** *Start after* (they start together) | as above | one target per action |

> 💬 *Five console screens, or 30 lines of YAML in Git. Both make the same template: the console to understand it, the code to repeat it.*
