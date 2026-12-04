#!/bin/bash
# Deletes version 01, 02, 03, both (01+02) or all (no final snapshot: DeletionPolicy Delete).
# Then deletes the shared network (stack quick-demo-rds-00-vpc), but only when no version stack
# remains: CloudFormation refuses to delete it while a version still imports its exports.
#   ./scripts/cleanup.sh --version all --profile main --region eu-west-1
#   --version is required (no default, so nothing is deleted by accident):
#     00 (the shared VPC only, if no version uses it) | 01 | 02 | 03 | both (01+02) | all

set -uo pipefail
VERSION=""; PROFILE=""; REGION=""
usage() {
  echo "Usage: $0 --version 00|01|02|03|both|all [--profile P] [--region R]"
  echo "  00 = the shared VPC only (if no version uses it). 01, 02, 03 = one version."
  echo "  both = 01 + 02. all = 01 + 02 + 03. The shared VPC goes too once no version remains."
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
NETWORK_STACK=quick-demo-rds-00-vpc
VERSION_STACKS="quick-demo-rds-01-standby quick-demo-rds-02-cluster quick-demo-rds-03-aurora"
case "$VERSION" in
  00)   STACKS="" ;;
  01)   STACKS="quick-demo-rds-01-standby" ;;
  02)   STACKS="quick-demo-rds-02-cluster" ;;
  03)   STACKS="quick-demo-rds-03-aurora" ;;
  both) STACKS="quick-demo-rds-01-standby quick-demo-rds-02-cluster" ;;
  all)  STACKS="$VERSION_STACKS" ;;
  *) usage; exit 1 ;;
esac
[ -n "$REGION" ] || REGION=$(aws configure get region ${PROFILE:+--profile "$PROFILE"} || true)
[ -n "$REGION" ] || { echo "No Region found: use --region"; exit 1; }
aws_() { aws ${PROFILE:+--profile "$PROFILE"} --region "$REGION" "$@"; }

# True if the stack exists. Any error other than "does not exist" counts as "exists" (safe side).
stack_exists() {
  local out
  out=$(aws_ cloudformation describe-stacks --stack-name "$1" --query "Stacks[0].StackStatus" \
    --output text 2>&1) && return 0
  case "$out" in *"does not exist"*) return 1 ;; *) return 0 ;; esac
}

# --- 1. The versions, in parallel --------------------------------------------------------
for stack in $STACKS; do
  echo "Deleting $stack..."
  aws_ cloudformation delete-stack --stack-name "$stack"
done
for stack in $STACKS; do
  aws_ cloudformation wait stack-delete-complete --stack-name "$stack" \
    && echo "$stack deleted" || echo "$stack: deletion failed, see the CloudFormation console"
done

# --- 2. The shared network, last, if no version uses it anymore ---------------------------
REMAINING=""
for stack in $VERSION_STACKS; do
  stack_exists "$stack" && REMAINING="$REMAINING $stack"
done
if [ -n "$REMAINING" ]; then
  echo "$NETWORK_STACK kept: still imported by$REMAINING"
  [ "$VERSION" = 00 ] && echo "   Delete those versions first (e.g. --version all deletes everything)."
elif stack_exists "$NETWORK_STACK"; then
  echo "Deleting $NETWORK_STACK (shared VPC)..."
  aws_ cloudformation delete-stack --stack-name "$NETWORK_STACK"
  aws_ cloudformation wait stack-delete-complete --stack-name "$NETWORK_STACK" \
    && echo "$NETWORK_STACK deleted" \
    || echo "$NETWORK_STACK: deletion failed, see the CloudFormation console"
elif [ "$VERSION" = 00 ]; then
  echo "$NETWORK_STACK: nothing to delete"
fi
