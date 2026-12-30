variable "validation_queue_name" {
  description = "Existing validation queue in eu-west-1, supplied in private tfvars."
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("^[A-Za-z0-9_-]{1,128}$", var.validation_queue_name)) && var.validation_queue_name != "coppersushi-forecast-operations"
    error_message = "Supply a distinct Batch validation queue name."
  }
}

data "aws_partition" "current" {}

locals {
  guard_name   = "monthly-batch-guard"
  batch_region = "eu-west-1"
  batch_arn    = "arn:${data.aws_partition.current.partition}:batch:${local.batch_region}:${var.account_id}"
  guard_queues = [
    for name in ["coppersushi-forecast-operations", var.validation_queue_name] :
    "${local.batch_arn}:job-queue/${name}"
  ]
}

data "archive_file" "batch_guard" {
  type        = "zip"
  source_file = "${path.module}/guard.py"
  output_path = "${path.module}/.terraform/monthly-batch-guard.zip"
}

resource "aws_cloudwatch_log_group" "batch_guard" {
  name              = "/aws/lambda/${local.guard_name}"
  retention_in_days = 14
}

resource "aws_iam_role" "batch_guard" {
  name = local.guard_name
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "batch_guard" {
  name = "enforce-budget"
  role = aws_iam_role.batch_guard.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "budgets:ViewBudget"
        Resource = "arn:${data.aws_partition.current.partition}:budgets::${var.account_id}:budget/${aws_budgets_budget.monthly_cost.name}"
      },
      {
        Effect   = "Allow"
        Action   = ["batch:DescribeJobQueues", "batch:ListJobs"]
        Resource = "*"
        Condition = {
          StringEquals = { "aws:RequestedRegion" = local.batch_region }
        }
      },
      {
        Effect   = "Allow"
        Action   = "batch:UpdateJobQueue"
        Resource = local.guard_queues
      },
      {
        Effect   = "Allow"
        Action   = "batch:TerminateJob"
        Resource = "${local.batch_arn}:job/*"
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.batch_guard.arn}:*"
      },
    ]
  })
}

resource "aws_lambda_function" "batch_guard" {
  function_name    = local.guard_name
  role             = aws_iam_role.batch_guard.arn
  runtime          = "python3.13"
  handler          = "guard.handler"
  timeout          = 300
  filename         = data.archive_file.batch_guard.output_path
  source_code_hash = data.archive_file.batch_guard.output_base64sha256

  environment {
    variables = {
      ACCOUNT = var.account_id
      BUDGET  = aws_budgets_budget.monthly_cost.name
      QUEUES  = join(",", local.guard_queues)
    }
  }
}

resource "aws_cloudwatch_event_rule" "batch_guard" {
  name                = local.guard_name
  schedule_expression = "rate(10 minutes)"
}

resource "aws_lambda_permission" "batch_guard" {
  statement_id  = "AllowBudgetCheck"
  function_name = aws_lambda_function.batch_guard.function_name
  action        = "lambda:InvokeFunction"
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.batch_guard.arn
}

resource "aws_cloudwatch_event_target" "batch_guard" {
  rule      = aws_cloudwatch_event_rule.batch_guard.name
  target_id = "CheckBudget"
  arn       = aws_lambda_function.batch_guard.arn

  retry_policy {
    maximum_retry_attempts       = 1
    maximum_event_age_in_seconds = 300
  }

  depends_on = [
    aws_iam_role_policy.batch_guard,
    aws_lambda_permission.batch_guard,
  ]
}
