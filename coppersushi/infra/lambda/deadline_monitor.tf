variable "critical_elements_first_delivery_day" {
  description = "First delivery date monitored for the daily publication deadline. Set once on rollout."
  type        = string
  default     = null
  validation {
    condition     = var.critical_elements_first_delivery_day == null || can(formatdate("YYYY-MM-DD", "${var.critical_elements_first_delivery_day}T00:00:00Z"))
    error_message = "Use an ISO delivery date (YYYY-MM-DD)."
  }
}

locals {
  deadline_monitor_enabled = var.critical_elements_first_delivery_day != null
  deadline_monitor_name    = "coppersushi-trial-critical-elements-check"
  deadline_monitor_prefix  = "${aws_s3_bucket.cache.arn}/market-data/decisions/cnec"
  deadline_runbook         = "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/infra/lambda/README.md#critical-elements-deadline-alarms"
}

resource "aws_cloudwatch_log_group" "deadline_monitor" {
  count             = local.deadline_monitor_enabled ? 1 : 0
  name              = "/aws/lambda/${local.deadline_monitor_name}"
  retention_in_days = 7
}

resource "aws_iam_role" "deadline_monitor" {
  count              = local.deadline_monitor_enabled ? 1 : 0
  name_prefix        = "coppersushi-deadline-monitor-"
  assume_role_policy = aws_iam_role.producer.assume_role_policy
}

resource "aws_iam_role_policy" "deadline_monitor" {
  count = local.deadline_monitor_enabled ? 1 : 0
  role  = aws_iam_role.deadline_monitor[0].id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = "s3:ListBucket", Resource = aws_s3_bucket.cache.arn },
    { Effect = "Allow", Action = "s3:GetObject", Resource = "${aws_s3_bucket.cache.arn}/data/cnec/v3/*/manifest.json" },
    { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"], Resource = ["${local.deadline_monitor_prefix}/first-publication/*", "${local.deadline_monitor_prefix}/deadline/*"] },
    { Effect = "Allow", Action = "s3:DeleteObject", Resource = "${local.deadline_monitor_prefix}/deadline/active-check.json" },
    { Effect = "Allow", Action = "cloudwatch:PutMetricData", Resource = "*", Condition = { StringEquals = { "cloudwatch:namespace" = "CopperSushi/CriticalElements" } } },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.deadline_monitor[0].arn}:*" }
  ] })
}

resource "aws_lambda_function" "deadline_monitor" {
  count         = local.deadline_monitor_enabled ? 1 : 0
  function_name = local.deadline_monitor_name
  role          = aws_iam_role.deadline_monitor[0].arn
  package_type  = "Image"
  image_uri     = var.producer_image_uri
  architectures = ["x86_64"]
  memory_size   = 1536
  timeout       = 240
  image_config { command = ["coppersushi.pipelines.cnec.data_sources.deadline_monitor.handler"] }
  environment {
    variables = {
      COPPERSUSHI_CACHE_BUCKET = aws_s3_bucket.cache.id
      FIRST_DELIVERY_DAY       = var.critical_elements_first_delivery_day
      PUBLICATION_DEADLINE     = jsonencode(local.critical_elements_deadline)
      HOME                     = "/tmp"
    }
  }
  lifecycle {
    precondition {
      condition     = var.producer_image_uri != null && var.market_collector_alert_topic_arn != null
      error_message = "The deadline monitor requires a publisher image and the operator SNS topic."
    }
  }
  depends_on = [aws_iam_role_policy.deadline_monitor]
}

resource "aws_iam_role_policy" "deadline_schedule" {
  count = local.deadline_monitor_enabled ? 1 : 0
  role  = aws_iam_role.publication_schedule.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.deadline_monitor[0].arn
  }] })
}

resource "aws_scheduler_schedule" "deadline_monitor" {
  count = local.deadline_monitor_enabled ? 1 : 0
  name  = local.deadline_monitor_name
  # The five-minute heartbeat grid includes the exact configured deadline minute.
  schedule_expression          = "cron(${local.critical_elements_deadline.minute % 5}/5 * * * ? *)"
  schedule_expression_timezone = local.critical_elements_deadline.timezone
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_lambda_function.deadline_monitor[0].arn
    role_arn = aws_iam_role.publication_schedule.arn
    input    = "{\"scheduled_at\":\"<aws.scheduler.scheduled-time>\"}"
    retry_policy {
      maximum_event_age_in_seconds = 300
      maximum_retry_attempts       = 2
    }
  }
  depends_on = [aws_iam_role_policy.deadline_schedule]
}

resource "aws_cloudwatch_metric_alarm" "deadline_overdue" {
  count               = local.deadline_monitor_enabled ? 1 : 0
  alarm_name          = "coppersushi-critical-elements-overdue"
  alarm_description   = "Critical Elements ⚡️ has overdue maps. Read the checkpoint for delivery dates and the producer logs for input diagnostics. ${local.deadline_runbook}"
  namespace           = "CopperSushi/CriticalElements"
  metric_name         = "OverdueDeliveryDays"
  period              = 300
  statistic           = "Maximum"
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "ignore"
  alarm_actions       = [var.market_collector_alert_topic_arn]
}

resource "aws_cloudwatch_metric_alarm" "deadline_check_missing" {
  count               = local.deadline_monitor_enabled ? 1 : 0
  alarm_name          = "coppersushi-critical-elements-check-missing"
  alarm_description   = "Critical Elements ⚡️ deadline checker stopped reporting. Check its schedule, logs and permissions. ${local.deadline_runbook}"
  namespace           = "CopperSushi/CriticalElements"
  metric_name         = "OverdueDeliveryDays"
  period              = 300
  statistic           = "SampleCount"
  evaluation_periods  = 3
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  treat_missing_data  = "breaching"
  alarm_actions       = [var.market_collector_alert_topic_arn]
}
