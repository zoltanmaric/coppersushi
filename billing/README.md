# AWS account budget

This Terraform root owns the account-wide monthly cost budget and its three
email alerts. The $30 USD budget alerts above $25.50 and $30 in actual spend
and above $30 in forecast spend.

Use the existing private deployment directory `.secrets/aws-budget/` in the
primary checkout. Set `BUDGET_STATE_DIR` to its absolute path and select the
billing account's credentials through `AWS_PROFILE`. Keep the directory
restricted to its operator. It holds the authoritative state, including the
recipient address, and `terraform.tfvars.json` with `account_id`, `budget_name`
and `recipient_email`. Terraform can show the address in a notification diff.
Keep state, variables, plan files and plan output in that directory.

From the checkout with the Terraform source:

```sh
umask 077
terraform -chdir=billing init -reconfigure -backend-config="path=$BUDGET_STATE_DIR/terraform.tfstate"
terraform -chdir=billing state list
terraform -chdir=billing plan -input=false -detailed-exitcode -var-file="$BUDGET_STATE_DIR/terraform.tfvars.json" >"$BUDGET_STATE_DIR/plan.log" 2>&1
```

The state should contain `aws_budgets_budget.monthly_cost`. If it is missing,
locate the existing state before proceeding. When adopting an existing budget
for the first time, use `terraform import` with the same variable file and the
ID in `AccountID:BudgetName` format. Capture import output in the private
directory as well. A full plan after import should exit 0.
Import and plan leave the live budget and its email subscriptions in place.
