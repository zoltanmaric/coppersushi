module "batch_guard" {
  source         = "git::https://github.com/zoltanmaric/zaprega.git//packages/aws-batch-budget-guard?ref=b5d3ce02c8e4614e40d94bd0b1f7eb278c968260"
  budget_name    = aws_budgets_budget.monthly_cost.name
  batch_region   = "eu-west-1"
  queue_names    = ["coppersushi-forecast-operations"]
  thresholds_usd = { block = 40, stop = 50 }
}
