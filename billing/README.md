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
directory as well. A full plan after import should exit 0.
Import and plan leave the live budget and its email subscriptions in place.
