# AWS account budget

This Terraform root owns the account-wide monthly cost budget and its three
email alerts. It excludes credits, refunds and tax. The $30 USD budget alerts above $25.50 and $30 in actual spend
and above $30 in forecast spend.

Run `apm install --frozen` at the repository root before Terraform
initialization and whenever [the APM lock](../apm.lock.yaml) changes.
Use Microsoft APM 0.39.2. Terraform reads the installed module from
`apm_modules/`. Review changes to the guard when updating Zaprega.

Use the existing private deployment directory `.secrets/aws-budget/` in the
primary checkout. Set `BUDGET_STATE_DIR` to its absolute path and select the
billing account's credentials through `AWS_PROFILE`. Keep the directory
restricted to its operator. It holds the authoritative state, including the
recipient address, and `terraform.tfvars.json` with `account_id`, `budget_name`
and `recipient_email`. Terraform can show the address in a notification diff.
Keep state, variables, plan files and plan output in that directory.

From this directory:

```sh
(
  umask 077
  export TF_WORKSPACE=default
  terraform init -reconfigure -backend-config="path=$BUDGET_STATE_DIR/terraform.tfstate" || exit 1
  resources=$(terraform state list) || exit 1
  printf '%s\n' "$resources" | grep -Fxq 'aws_budgets_budget.monthly_cost' || {
    echo "The imported budget is missing from state. Locate the authoritative state." >&2
    exit 1
  }
  terraform plan -input=false -detailed-exitcode -var-file="$BUDGET_STATE_DIR/terraform.tfvars.json" >"$BUDGET_STATE_DIR/plan.log" 2>&1
)
```

The plan exits 0 for no changes, 1 for an error, and 2 for proposed changes.
Review the private log. Stop if a plan proposes unexpected notification changes.
The [pinned provider](https://github.com/hashicorp/terraform-provider-aws/blob/v6.70.0/internal/service/budgets/budget.go#L709-L744)
deletes changed notifications before recreating them. A failed apply can leave
alerts missing even with `prevent_destroy` on the budget.

When adopting an existing budget, use `terraform import` with the same
variable file and the ID in `AccountID:BudgetName` format. Set
`TF_WORKSPACE=default` for init and import. Capture import output in the
private directory. Import and plan leave the live budget and its email
subscriptions in place.

## Batch spending controls

The [guard configuration](guard.tf) selects the forecast queue. A block
can interrupt scheduled training, daily forecasts and deadline checks.
Schedules remain enabled. The forecast Terraform root ignores queue state
so an ordinary apply preserves the block. Use
`queue=coppersushi-forecast-operations` for manual recovery.

The shared Zaprega module owns the handler,
tests, permissions, log group and EventBridge schedule. Keep the ZIP
under `.terraform/` between plan and apply. Verify that the recipient
is active on all three alerts in the AWS Budgets console.

Every ten minutes, EventBridge invokes a Lambda function. It reads the
account's monthly actual USD cost before credits, refunds and tax.
AWS billing data can lag by hours. The controls cannot guarantee a $50 cap.

- At $40 the function disables submissions to the selected queue in
  eu-west-1. Previously accepted jobs can still start or finish.
- At $50 it also cancels waiting jobs and terminates active jobs. A later
  check catches jobs that changed state during the scan. Batch job IDs
  have no queue prefix. IAM permits termination of jobs in this account
  and region. The function only takes IDs from the selected queue.
- Websites, APIs, storage and security services stay online and can still
  incur charges. A stopped job may leave partial output.

After deployment, check the latest spend and any failures in the
`/aws/lambda/monthly-batch-guard` log group in us-east-1. Check Lambda
Errors and Invocations if the log is missing. Verify the queue states
with `aws batch describe-job-queues --region eu-west-1` in the same account.

Queues stay disabled across month boundaries. After investigating the
cause and confirming reported spending is below $40, restore the queue
manually with the correct AWS profile and queue ARN.

```sh
aws batch update-job-queue --region eu-west-1 --job-queue "$queue" --state ENABLED
```

Reopening does not restart terminated jobs. Review partial results before
resubmitting. A later check disables submissions again if usage is still high.
