variable "market_collector_image_uri" {
  description = "Digest URI of the market-collector image. Set separately from the CNEC consumer."
  type        = string
  default     = null
}

variable "market_collector_alert_topic_arn" {
  description = "Same-region standard SNS topic for dropped schedule deliveries and failed collector invocations."
  type        = string
  default     = null
}

variable "route_entsoe_failures" {
  description = "Switch ENTSO-E from direct SNS to the verified deadline-aware alert route."
  type        = bool
  default     = false
}

variable "route_jao_failures" {
  description = "Route JAO failures through the shared verified-timeout filter."
  type        = bool
  default     = false
}

locals {
  public_forecast_editions = "${aws_s3_bucket.cache.arn}/data/forecasts/editions/????-??-??.json"
  smard_function_arn       = "arn:aws:lambda:${var.region}:${data.aws_caller_identity.current.account_id}:function:coppersushi-trial-market-smard"
  filter_timeouts          = { entsoe = var.route_entsoe_failures, jao = var.route_jao_failures }
  market_actionable_conditions = [
    { detail = { requestContext = { condition = [{ exists = false }, { "anything-but" = "RetriesExhausted" }] } } },
    { detail = { responsePayload = { errorType = [{ exists = false }, { "anything-but" = ["EntsoeReadTimeoutOnly", "PublisherReadTimeoutOnly"] }] } } }
  ]
  market_async_retries = 2
  market_publishers    = var.market_collector_image_uri == null ? toset([]) : toset(["entsoe", "electricity_maps", "smard", "jao"])
  market_windows = {
    morning   = { cron = "cron(0,15,30,45 9-10 * * ? *)", offset = 0 }
    afternoon = { cron = "cron(0,30 13-18 * * ? *)", offset = 1 }
  }
  market_schedules = { for pair in setproduct(local.market_publishers, keys(local.market_windows)) :
    "${pair[0]}-${pair[1]}" => { publisher = pair[0], window = local.market_windows[pair[1]] }
  }
}

resource "aws_cloudwatch_log_group" "market_archive" {
  for_each          = local.market_publishers
  name              = "/aws/lambda/coppersushi-trial-market-${each.key}"
  retention_in_days = 7
}

resource "aws_iam_role" "market_archive" {
  count       = var.market_collector_image_uri == null ? 0 : 1
  name_prefix = "coppersushi-market-"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole"
  }] })
}

resource "aws_iam_role_policy" "market_archive" {
  count = var.market_collector_image_uri == null ? 0 : 1
  role  = aws_iam_role.market_archive[0].id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["sns:Publish"], Resource = var.market_collector_alert_topic_arn },
    { Effect = "Allow", Action = ["events:PutEvents"], Resource = aws_cloudwatch_event_bus.entsoe_failures[0].arn },
    { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"], Resource = "${aws_s3_bucket.cache.arn}/market-data/*" },
    { Effect = "Allow", Action = "s3:GetObject", Resource = local.public_forecast_editions,
    Condition = { ArnEquals = { "lambda:SourceFunctionArn" = local.smard_function_arn } } },
    { Effect = "Allow", Action = "s3:PutObject", Resource = local.public_forecast_editions,
    Condition = { ArnEquals = { "lambda:SourceFunctionArn" = local.smard_function_arn }, Null = { "s3:if-match" = "false" } } },
    { Effect = "Allow", Action = "s3:ListBucket", Resource = aws_s3_bucket.cache.arn, Condition = { StringLike = { "s3:prefix" = ["market-data/*", "data/forecasts/editions/????-??-??.json"] } } },
    { Effect = "Allow", Action = "secretsmanager:GetSecretValue", Resource = aws_secretsmanager_secret.api.arn },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = [for group in aws_cloudwatch_log_group.market_archive : "${group.arn}:*"] }
  ] })
  lifecycle {
    precondition {
      condition     = try(split(":", var.market_collector_alert_topic_arn)[2] == "sns" && split(":", var.market_collector_alert_topic_arn)[3] == var.region && !endswith(var.market_collector_alert_topic_arn, ".fifo"), false)
      error_message = "Enable market collection with a standard SNS topic in the collector region."
    }
  }
}

resource "aws_lambda_function" "market_archive" {
  for_each      = local.market_publishers
  function_name = "coppersushi-trial-market-${each.key}"
  role          = aws_iam_role.market_archive[0].arn
  package_type  = "Image"
  image_uri     = var.market_collector_image_uri
  architectures = ["x86_64"]
  memory_size   = 2048
  timeout       = 900
  image_config { command = ["coppersushi.pipelines.market_data.data_sources.market_collection_handler.handler"] }
  environment {
    variables = {
      COPPERSUSHI_CACHE_BUCKET          = aws_s3_bucket.cache.id
      COPPERSUSHI_SECRET_ID             = aws_secretsmanager_secret.api.arn
      XDG_CACHE_HOME                    = "/tmp/cache"
      HOME                              = "/tmp"
      COPPERSUSHI_MARKET_ASYNC_ATTEMPTS = tostring(1 + local.market_async_retries)
    }
  }
  depends_on = [aws_iam_role_policy.market_archive]
}

resource "aws_lambda_function_event_invoke_config" "market_archive" {
  for_each               = aws_lambda_function.market_archive
  function_name          = each.value.function_name
  maximum_retry_attempts = local.market_async_retries
  destination_config {
    on_failure {
      destination = (var.route_market_incidents || lookup(local.filter_timeouts, each.key, false)) ? aws_cloudwatch_event_bus.entsoe_failures[0].arn : var.market_collector_alert_topic_arn
    }
  }
  depends_on = [
    terraform_data.market_incident_activation,
    aws_cloudwatch_event_target.entsoe_alert,
    aws_cloudwatch_event_target.market_edition,
    aws_cloudwatch_metric_alarm.entsoe_delivery,
  ]
}

resource "aws_iam_role_policy" "market_schedule" {
  count = var.market_collector_image_uri == null ? 0 : 1
  role  = aws_iam_role.publication_schedule.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect = "Allow", Action = "lambda:InvokeFunction", Resource = [for fn in aws_lambda_function.market_archive : fn.arn]
  }] })
}

resource "aws_scheduler_schedule_group" "market_archive" {
  count = var.market_collector_image_uri == null ? 0 : 1
  name  = "coppersushi-market-archive"
}

resource "aws_cloudwatch_metric_alarm" "market_schedule_dropped" {
  count               = var.market_collector_image_uri == null ? 0 : 1
  alarm_name          = "coppersushi-market-schedule-dropped"
  alarm_description   = "Poll never started. Market Scheduler exhausted delivery retries before Lambda accepted the event. Inspect the market schedule group and its target permissions."
  namespace           = "AWS/Scheduler"
  metric_name         = "InvocationDroppedCount"
  dimensions          = { ScheduleGroup = aws_scheduler_schedule_group.market_archive[0].name }
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.market_collector_alert_topic_arn]
}

resource "aws_scheduler_schedule" "market_archive" {
  for_each                     = local.market_schedules
  name                         = "coppersushi-market-${each.key}"
  group_name                   = aws_scheduler_schedule_group.market_archive[0].name
  schedule_expression          = each.value.window.cron
  schedule_expression_timezone = "Europe/Berlin"
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_lambda_function.market_archive[each.value.publisher].arn
    role_arn = aws_iam_role.publication_schedule.arn
    input    = "{\"publisher\":\"${each.value.publisher}\",\"scheduled_at\":\"<aws.scheduler.scheduled-time>\",\"day_offset\":${each.value.window.offset}}"
    retry_policy {
      maximum_event_age_in_seconds = 300
      maximum_retry_attempts       = 2
    }
  }
  depends_on = [aws_iam_role_policy.market_schedule, aws_lambda_function_event_invoke_config.market_archive, aws_cloudwatch_metric_alarm.market_schedule_dropped]
}

# Both publishers share this bus. Keep the deployed name and accept the old
# error type during image updates and retries of in-flight ENTSO-E events.
resource "aws_cloudwatch_event_bus" "entsoe_failures" {
  count = var.market_collector_image_uri == null ? 0 : 1
  name  = "coppersushi-entsoe-failures"
}

resource "aws_cloudwatch_event_rule" "entsoe_alert" {
  count          = var.market_collector_image_uri == null ? 0 : 1
  name           = "coppersushi-entsoe-actionable-failure"
  event_bus_name = aws_cloudwatch_event_bus.entsoe_failures[0].name
  event_pattern = var.route_market_incidents ? jsonencode(local.market_failure_pattern) : jsonencode({
    "$or" = local.market_actionable_conditions
  })
  lifecycle {
    precondition {
      condition     = !var.route_market_incidents || length(jsonencode(local.market_failure_pattern)) <= 2048
      error_message = "The market incident EventBridge pattern must fit the 2,048-character rule quota."
    }
  }
}

resource "aws_iam_role" "entsoe_alert" {
  count       = var.market_collector_image_uri == null ? 0 : 1
  name_prefix = "coppersushi-entsoe-alert-"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Allow", Principal = { Service = "events.amazonaws.com" }, Action = "sts:AssumeRole",
    Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.entsoe_alert[0].arn } }
  }] })
}

resource "aws_iam_role_policy" "entsoe_alert" {
  count = var.market_collector_image_uri == null ? 0 : 1
  role  = aws_iam_role.entsoe_alert[0].id
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect = "Allow", Action = "sns:Publish", Resource = var.market_collector_alert_topic_arn
  }] })
}

resource "aws_cloudwatch_event_target" "entsoe_alert" {
  count          = var.market_collector_image_uri == null ? 0 : 1
  rule           = aws_cloudwatch_event_rule.entsoe_alert[0].name
  event_bus_name = aws_cloudwatch_event_bus.entsoe_failures[0].name
  # Replace the ARN under the existing target ID during cutover.
  arn      = var.route_market_incidents ? aws_lambda_function.market_incident["handler"].arn : var.market_collector_alert_topic_arn
  role_arn = var.route_market_incidents ? null : aws_iam_role.entsoe_alert[0].arn
  dynamic "dead_letter_config" {
    for_each = var.route_market_incidents && local.market_incidents_configured ? [aws_sqs_queue.market_incident_dead_letter[0].arn] : []
    content {
      arn = dead_letter_config.value
    }
  }
  depends_on = [
    terraform_data.market_incident_activation,
    aws_iam_role_policy.entsoe_alert,
    aws_lambda_permission.market_incident,
    aws_sqs_queue_policy.market_incident_dead_letter,
    aws_lambda_function_event_invoke_config.market_incident,
    aws_lambda_event_source_mapping.market_incident_notifications,
  ]
}

resource "aws_cloudwatch_metric_alarm" "entsoe_delivery" {
  for_each = var.market_collector_image_uri == null ? {} : merge({
    destination = {
      alarm_name  = "coppersushi-market-entsoe-destination-failed"
      description = "Lambda could not deliver an exhausted ENTSO-E event. Inspect the asynchronous invocation destination."
      namespace   = "AWS/Lambda"
      metric      = "DestinationDeliveryFailures"
      dimensions  = { FunctionName = aws_lambda_function.market_archive["entsoe"].function_name }
    }
    jao_destination = {
      alarm_name  = "coppersushi-market-jao-destination-failed"
      description = "Lambda could not deliver an exhausted JAO event. Inspect the asynchronous invocation destination."
      namespace   = "AWS/Lambda"
      metric      = "DestinationDeliveryFailures"
      dimensions  = { FunctionName = aws_lambda_function.market_archive["jao"].function_name }
    }
    alert_delivery = {
      alarm_name  = "coppersushi-market-entsoe-alert-delivery-failed"
      description = "EventBridge could not forward an actionable market collector failure. Inspect the rule target and its permissions."
      namespace   = "AWS/Events"
      metric      = "FailedInvocations"
      dimensions  = { EventBusName = aws_cloudwatch_event_bus.entsoe_failures[0].name, RuleName = aws_cloudwatch_event_rule.entsoe_alert[0].name }
    }
    }, local.market_incidents_configured ? {
    for publisher, fn in aws_lambda_function.market_archive : "${publisher}_destination" => {
      alarm_name  = "coppersushi-market-${publisher}-destination-failed"
      description = "Lambda could not deliver an exhausted ${publisher} event. Inspect the asynchronous invocation destination."
      namespace   = "AWS/Lambda"
      metric      = "DestinationDeliveryFailures"
      dimensions  = { FunctionName = fn.function_name }
    } if !contains(["entsoe", "jao"], publisher)
  } : {})
  alarm_name          = each.value.alarm_name
  alarm_description   = each.value.description
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.market_collector_alert_topic_arn]
}
