#!/bin/bash
# Deploys the shared VPC alone (00), or a version 01, 02, 03, or several in parallel (for the race).
# Run it 30 minutes before class: creating a Multi-AZ database takes 15 to 25 minutes.
#
#   ./scripts/deploy.sh --version 00 --profile main --region eu-west-1
#   ./scripts/deploy.sh --version all --profile main --region eu-west-1
#   --version is required (no default, so nothing starts by accident):
#     00 (the shared VPC only) | 01 | 02 | 03 | both (01+02) | all (01+02+03)
#
# 1. The shared network first (00-vpc-features-bootstrap, stack quick-demo-rds-00-vpc): one VPC
#    for all versions, created once, then imported by them. Nothing to do if it already exists.
# 2. Then the versions, in parallel. The DB007 agent (agent/db007_agent.py) is compressed and
#    injected into the user data of each template: one single source for all versions.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION=""; PROFILE=""; REGION=""
usage() {
  echo "Usage: $0 --version 00|01|02|03|both|all [--profile P] [--region R]"
  echo "  00 = the shared VPC only. 01, 02, 03 = one version (the VPC is created first if needed)."
  echo "  both = 01 + 02. all = 01 + 02 + 03 (the race)."
}
while [ $# -gt 0 ]; do
  case "$1" in
    --version) VERSION="$2"; shift 2 ;;
    --profile) PROFILE="$2"; shift 2 ;;
    --region)  REGION="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; exit 1 ;;
  esac
done
case "$VERSION" in
  00)   DIRS="" ;;
  01)   DIRS="01-standby-multi-az" ;;
  02)   DIRS="02-multi-az-db-cluster" ;;
  03)   DIRS="03-aurora-postgresql" ;;
  both) DIRS="01-standby-multi-az 02-multi-az-db-cluster" ;;
  all)  DIRS="01-standby-multi-az 02-multi-az-db-cluster 03-aurora-postgresql" ;;
  *) usage; exit 1 ;;
esac
[ -n "$REGION" ] || REGION=$(aws configure get region ${PROFILE:+--profile "$PROFILE"} || true)
[ -n "$REGION" ] || { echo "No Region found: use --region"; exit 1; }
aws_() { aws ${PROFILE:+--profile "$PROFILE"} --region "$REGION" "$@"; }
NETWORK_STACK=quick-demo-rds-00-vpc
stack_of() {
  case "$1" in
    01-standby-multi-az)    echo quick-demo-rds-01-standby ;;
    02-multi-az-db-cluster) echo quick-demo-rds-02-cluster ;;
    03-aurora-postgresql)   echo quick-demo-rds-03-aurora ;;
  esac
}

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# --- 1. The shared network (about 1 minute the first time) --------------------------------
echo "Deploying $NETWORK_STACK (00-vpc-features-bootstrap, shared VPC) in $REGION..."
if ! aws_ cloudformation deploy --template-file "$ROOT/00-vpc-features-bootstrap/template.yaml" \
    --stack-name "$NETWORK_STACK" --no-fail-on-empty-changeset > "$WORK/00.log" 2>&1; then
  echo "== $NETWORK_STACK: FAILED"; sed 's/^/   /' "$WORK/00.log"
  echo "   Details: CloudFormation console > $NETWORK_STACK > Events"
  exit 1
fi
echo "== $NETWORK_STACK: ready"
if [ "$VERSION" = 00 ]; then
  aws_ cloudformation describe-stacks --stack-name "$NETWORK_STACK" \
    --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" --output text | sed 's/^/   /'
  echo; echo "Shared VPC only. Next: $0 --version 01 (or 02, 03, both, all)"
  exit 0
fi

# --- 2. The versions, in parallel -----------------------------------------------------------
AGENT=$(gzip -9 -n -c "$ROOT/agent/db007_agent.py" | base64 | tr -d '\n')
for dir in $DIRS; do
  stack=$(stack_of "$dir")
  sed "s|__DB007_AGENT_B64GZ__|$AGENT|" "$ROOT/$dir/template.yaml" > "$WORK/$dir.yaml"
  echo "Deploying $stack ($dir) in $REGION... log: $WORK/$dir.log"
  aws_ cloudformation deploy --template-file "$WORK/$dir.yaml" --stack-name "$stack" \
    --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
    --parameter-overrides "NetworkStackName=$NETWORK_STACK" > "$WORK/$dir.log" 2>&1 &
  echo $! > "$WORK/$dir.pid"
done
echo "Creating the database(s): 15 to 25 minutes. Time for a coffee."

FAILED=0
for dir in $DIRS; do
  stack=$(stack_of "$dir")
  if wait "$(cat "$WORK/$dir.pid")"; then
    echo; echo "== $stack: ready"
    aws_ cloudformation describe-stacks --stack-name "$stack" \
      --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" --output text | sed 's/^/   /'
  else
    FAILED=1
    echo; echo "== $stack: FAILED"; sed 's/^/   /' "$WORK/$dir.log"
    echo "   Details: CloudFormation console > $stack > Events"
  fi
done
echo
echo "The agent finishes installing about 2 minutes after the stack. Then: SessionManagerUrl > db007 status"
exit $FAILED
