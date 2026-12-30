module "batch_guard" {
  source         = "../apm_modules/zoltanmaric/zaprega/packages/aws-batch-budget-guard"
  budget_name    = aws_budgets_budget.monthly_cost.name
  batch_region   = "eu-west-1"
  queue_names    = ["coppersushi-forecast-operations"]
  thresholds_usd = { block = 40, stop = 50 }
}
