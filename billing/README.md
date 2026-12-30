# AWS account budget

This Terraform root owns the account-wide monthly cost budget and its three
email alerts. It excludes credits, refunds and tax. The $30 USD budget alerts above $25.50 and $30 in actual spend
and above $30 in forecast spend.

Use the existing private deployment directory `.secrets/aws-budget/` in the
primary checkout. Set `BUDGET_STATE_DIR` to its absolute path and select the
billing account's credentials through `AWS_PROFILE`. Keep the directory
restricted to its operator. It holds the authoritative state, including the
recipient address, and `terraform.tfvars.json` with `account_id`, `budget_name`,
`recipient_email` and `validation_queue_name`. Terraform can show the address in a notification diff.
Keep state, variables, plan files and plan output in that directory.

From the checkout with the Terraform source:

```sh
(
  umask 077
  export TF_WORKSPACE=default
  terraform -chdir=billing init -reconfigure -backend-config="path=$BUDGET_STATE_DIR/terraform.tfstate" || exit 1
  resources=$(terraform -chdir=billing state list) || exit 1
  printf '%s\n' "$resources" | grep -Fxq 'aws_budgets_budget.monthly_cost' || {
    echo "The imported budget is missing from state. Locate the authoritative state." >&2
    exit 1
  }
  terraform -chdir=billing plan -input=false -detailed-exitcode -var-file="$BUDGET_STATE_DIR/terraform.tfvars.json" >"$BUDGET_STATE_DIR/plan.log" 2>&1
)
```

The plan exits 0 for no changes, 1 for an error, and 2 for proposed changes.
Review the private log. Stop if a plan proposes unexpected notification changes.
The [pinned provider](https://github.com/hashicorp/terraform-provider-aws/blob/v6.70.0/internal/service/budgets/budget.go#L709-L744)
deletes changed notifications before recreating them. A failed apply can leave
alerts missing even with `prevent_destroy` on the budget.

When adopting an existing budget
for the first time, use `terraform import` with the same variable file and the
ID in `AccountID:BudgetName` format. Set `TF_WORKSPACE=default` for init and
import. Capture import output in the private
directory as well. If the guard stack does not exist, expect a stack addition.
If it exists outside this state, import it into `aws_cloudformation_stack.batch_guard`
by stack name before applying. Review any budget cost changes. Expect a clean
plan only after both resources match the configuration.
Import and plan leave the live budget and its email subscriptions in place.

## Batch spending controls

The billing root also manages [a CloudFormation stack](guard.yaml).
Set `validation_queue_name` in the private variable file to the existing
validation queue name. Verify both queue ARNs with the Batch API and
check the plan before applying. Expect an in-place budget update and a
new stack. Preserve the existing email subscriptions. Verify each
recipient is active in the AWS Budgets console.

The forecast queue serves scheduled training, daily issues and deadline
checks. A block can cause missed forecasts and checks. Schedules remain
enabled. Check workflow failures during a block. Forecast Terraform
ignores queue state so an ordinary apply cannot undo the block. Check the
same setting in any external owner of the validation queue before applying.

Run `python -B -m unittest test_guard` with PyYAML from this directory
and `cfn-lint -t guard.yaml -r us-east-1` for offline checks.

Every ten minutes, EventBridge invokes a Lambda function. It reads the
account's monthly actual USD cost before credits, refunds and tax.
AWS billing data can lag by hours. The controls cannot guarantee a $50 cap.

- At $40 the function disables submissions to the configured queues in
  eu-west-1. Previously accepted jobs can still start or finish.
- At $50 it also cancels waiting jobs and terminates active jobs. A later
  check catches jobs that changed state during the scan. Batch job IDs
  have no queue prefix. IAM permits termination of jobs in this account
  and region. The function only takes IDs from the configured queues.
- Websites, APIs, storage and security services stay online and can still
  incur charges. A stopped job may leave partial output.

After deployment, check the latest spend and any failures in the
`/aws/lambda/monthly-batch-guard` log group in us-east-1. Check Lambda
Errors and Invocations if the log is missing. Verify the queue states
with `aws batch describe-job-queues --region eu-west-1` in the same account.

Queues stay disabled across month boundaries. After investigating the
cause and confirming reported spending is below $40, restore each queue
manually with the correct AWS profile and queue ARN.

```sh
aws batch update-job-queue --region eu-west-1 --job-queue "$queue" --state ENABLED
```

Reopening does not restart terminated jobs. Review partial results before
resubmitting. A later check disables submissions again if usage is still high.
