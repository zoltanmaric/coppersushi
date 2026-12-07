variable "market_incident_image_uri" {
  description = "Immutable market-collector image with the incident handlers. Set before switching production routing."
  type        = string
  default     = null
}

variable "route_market_incidents" {
  description = "Route collector failures and new editions through the verified market incident handlers."
  type        = bool
  default     = false
}

locals {
  market_incidents_configured   = var.market_incident_image_uri != null
  market_incident_handlers      = local.market_incidents_configured ? toset(["handler", "notify"]) : toset([])
  market_incident_name          = "coppersushi-market-incidents"
  market_edition_prefix         = "market-data/editions/v1/"
  market_incident_read_prefixes = [local.market_edition_prefix, "market-data/outcomes/", "market-data/attempts/"]
  market_incident_function_names = {
    handler = "coppersushi-trial-market-incidents"
    notify  = "coppersushi-trial-market-incidents-notify"
  }
  market_failure_functions = {
    for publisher, fn in aws_lambda_function.market_archive :
    publisher => [fn.arn, "${fn.arn}:$LATEST"]
  }
  market_failure_unfiltered = flatten([
    for publisher, arns in local.market_failure_functions : arns
    if !lookup(local.filter_timeouts, publisher, false)
  ])
  market_failure_arns = flatten(values(local.market_failure_functions))
  market_failure_pattern = {
    source        = ["lambda"]
    "detail-type" = ["Lambda Function Invocation Result - Failure"]
    resources     = local.market_failure_arns
    # Keep functionArn within each OR branch. EventBridge otherwise replaces
    # an inner condition on this path with the rule's outer condition.
    "$or" = concat([
      { detail = { requestContext = { functionArn = local.market_failure_unfiltered } } }
      ], [
      for condition in local.market_actionable_conditions : {
        detail = merge(condition.detail, {
          requestContext = merge(try(condition.detail.requestContext, {}), {
            functionArn = local.market_failure_arns
          })
        })
      }
    ])
  }
}

resource "terraform_data" "market_incident_activation" {
  count = var.route_market_incidents ? 1 : 0
  lifecycle {
    precondition {
      condition     = local.market_incidents_configured && var.market_collector_image_uri != null
      error_message = "Market incident routing requires both the collector image and the staged incident image."
    }
  }
}

resource "aws_dynamodb_table" "market_incidents" {
  count                       = local.market_incidents_configured ? 1 : 0
  name                        = local.market_incident_name
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "scope"
  range_key                   = "record"
  stream_enabled              = true
  stream_view_type            = "NEW_IMAGE"
  deletion_protection_enabled = true

  attribute {
    name = "scope"
    type = "S"
  }
  attribute {
    name = "record"
    type = "S"
  }
}

resource "aws_sqs_queue" "market_incident_dead_letter" {
  count                     = local.market_incidents_configured ? 1 : 0
  name                      = "${local.market_incident_name}-dead-letter"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue_policy" "market_incident_dead_letter" {
  count     = local.market_incidents_configured ? 1 : 0
  queue_url = aws_sqs_queue.market_incident_dead_letter[0].url
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect   = "Allow", Principal = { Service = "events.amazonaws.com" }, Action = "sqs:SendMessage",
    Resource = aws_sqs_queue.market_incident_dead_letter[0].arn,
    Condition = {
      ArnEquals = { "aws:SourceArn" = [
        aws_cloudwatch_event_rule.entsoe_alert[0].arn,
        aws_cloudwatch_event_rule.market_edition[0].arn,
      ] }
    }
  }] })
}

resource "aws_cloudwatch_log_group" "market_incident" {
  for_each          = local.market_incident_handlers
  name              = "/aws/lambda/${local.market_incident_function_names[each.key]}"
  retention_in_days = 7
}

resource "aws_iam_role" "market_incident" {
  for_each    = local.market_incident_handlers
  name_prefix = "${local.market_incident_name}-${each.key}-"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole"
  }] })
}

locals {
  market_incident_permissions = {
    handler = [
      { Effect = "Allow", Action = ["dynamodb:PutItem"], Resource = try(aws_dynamodb_table.market_incidents[0].arn, null) },
      { Effect = "Allow", Action = ["s3:GetObject"], Resource = [for prefix in local.market_incident_read_prefixes : "${aws_s3_bucket.cache.arn}/${prefix}*"] },
      { Effect = "Allow", Action = ["s3:GetObjectVersion"], Resource = "${aws_s3_bucket.cache.arn}/${local.market_edition_prefix}*" },
      { Effect = "Allow", Action = ["s3:ListBucket"], Resource = aws_s3_bucket.cache.arn, Condition = { StringLike = { "s3:prefix" = "market-data/outcomes/*" } } },
    ]
    notify = [
      { Effect = "Allow", Action = ["dynamodb:UpdateItem"], Resource = try(aws_dynamodb_table.market_incidents[0].arn, null) },
      { Effect = "Allow", Action = ["dynamodb:DescribeStream", "dynamodb:GetRecords", "dynamodb:GetShardIterator", "dynamodb:ListStreams"], Resource = try(aws_dynamodb_table.market_incidents[0].stream_arn, null) },
      { Effect = "Allow", Action = ["sns:Publish"], Resource = var.market_collector_alert_topic_arn },
    ]
  }
}

resource "aws_iam_role_policy" "market_incident" {
  for_each = local.market_incident_handlers
  role     = aws_iam_role.market_incident[each.key].id
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.market_incident[each.key].arn}:*" },
    { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = aws_sqs_queue.market_incident_dead_letter[0].arn },
    { Effect = "Allow", Action = ["dynamodb:GetItem"], Resource = aws_dynamodb_table.market_incidents[0].arn },
  ], local.market_incident_permissions[each.key]) })
}

resource "aws_lambda_function" "market_incident" {
  for_each      = local.market_incident_handlers
  function_name = local.market_incident_function_names[each.key]
  role          = aws_iam_role.market_incident[each.key].arn
  package_type  = "Image"
  image_uri     = var.market_incident_image_uri
  architectures = ["x86_64"]
  memory_size   = each.key == "handler" ? 2048 : 512
  timeout       = each.key == "handler" ? 300 : 30
  # Serialize notification sends, including operator replays that overlap the stream.
  reserved_concurrent_executions = each.key == "notify" ? 1 : -1
  image_config {
    command = ["coppersushi.pipelines.market_data.data_sources.market_incident_handler.${each.key}"]
  }
  environment {
    variables = merge(
      { COPPERSUSHI_MARKET_INCIDENT_TABLE = aws_dynamodb_table.market_incidents[0].name },
      each.key == "handler" ? { COPPERSUSHI_CACHE_BUCKET = aws_s3_bucket.cache.id } : {
        COPPERSUSHI_MARKET_ALERT_TOPIC                   = var.market_collector_alert_topic_arn
      },
    )
  }
  depends_on = [aws_iam_role_policy.market_incident, aws_ecr_repository_policy.lambda]
  lifecycle {
    precondition {
      condition     = var.market_collector_image_uri != null && can(regex("@sha256:[a-f0-9]{64}$", var.market_incident_image_uri))
      error_message = "Stage the incident handlers with an immutable image digest while the market collector is configured."
    }
  }
}

resource "aws_lambda_function_event_invoke_config" "market_incident" {
  count                  = local.market_incidents_configured ? 1 : 0
  function_name          = aws_lambda_function.market_incident["handler"].function_name
  maximum_retry_attempts = 2
  destination_config {
    on_failure {
      destination = aws_sqs_queue.market_incident_dead_letter[0].arn
    }
  }
}

resource "aws_lambda_event_source_mapping" "market_incident_notifications" {
  count                         = local.market_incidents_configured ? 1 : 0
  event_source_arn              = aws_dynamodb_table.market_incidents[0].stream_arn
  function_name                 = aws_lambda_function.market_incident["notify"].arn
  starting_position             = "TRIM_HORIZON"
  batch_size                    = 1
  function_response_types       = ["ReportBatchItemFailures"]
  maximum_record_age_in_seconds = 3600
  destination_config {
    on_failure {
      destination_arn = aws_sqs_queue.market_incident_dead_letter[0].arn
    }
  }
  filter_criteria {
    filter {
      pattern = jsonencode({
        eventName = ["INSERT"]
        dynamodb  = { NewImage = { transition_id = { S = [{ exists = true }] } } }
      })
    }
  }
}

resource "aws_s3_bucket_notification" "market_editions" {
  count       = local.market_incidents_configured ? 1 : 0
  bucket      = aws_s3_bucket.cache.id
  eventbridge = true
}

resource "aws_cloudwatch_event_rule" "market_edition" {
  count = local.market_incidents_configured ? 1 : 0
  name  = "coppersushi-market-edition-created"
  state = var.route_market_incidents ? "ENABLED" : "DISABLED"
  event_pattern = jsonencode({
    source        = ["aws.s3"]
    "detail-type" = ["Object Created"]
    detail = {
      bucket = { name = [aws_s3_bucket.cache.id] }
      object = { key = [{ prefix = local.market_edition_prefix }] }
    }
  })
}

resource "aws_lambda_permission" "market_incident" {
  for_each      = local.market_incidents_configured ? toset(["failure", "edition"]) : toset([])
  statement_id  = "AllowMarketEventBridge-${each.key}"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.market_incident["handler"].function_name
  principal     = "events.amazonaws.com"
  source_arn    = each.key == "failure" ? aws_cloudwatch_event_rule.entsoe_alert[0].arn : aws_cloudwatch_event_rule.market_edition[0].arn
}

resource "aws_cloudwatch_event_target" "market_edition" {
  count = local.market_incidents_configured ? 1 : 0
  rule  = aws_cloudwatch_event_rule.market_edition[0].name
  arn   = aws_lambda_function.market_incident["handler"].arn
  dead_letter_config {
    arn = aws_sqs_queue.market_incident_dead_letter[0].arn
  }
  depends_on = [
    aws_lambda_permission.market_incident,
    aws_sqs_queue_policy.market_incident_dead_letter,
    aws_lambda_function_event_invoke_config.market_incident,
    aws_lambda_event_source_mapping.market_incident_notifications,
  ]
}

resource "aws_cloudwatch_metric_alarm" "market_incident_dead_letter" {
  count               = local.market_incidents_configured ? 1 : 0
  alarm_name          = "coppersushi-market-incidents-dead-letter"
  alarm_description   = "An incident event or notification reached the market dead-letter queue. Inspect the event or the pending transition and replay it."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.market_incident_dead_letter[0].name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.market_collector_alert_topic_arn]
}

resource "aws_cloudwatch_metric_alarm" "market_incident_destination" {
  for_each            = local.market_incident_handlers
  alarm_name          = "${local.market_incident_name}-${each.key}-destination-failed"
  alarm_description   = "Lambda could not send a failed incident invocation or notification to the market dead-letter queue."
  namespace           = "AWS/Lambda"
  metric_name         = "DestinationDeliveryFailures"
  dimensions          = { FunctionName = aws_lambda_function.market_incident[each.key].function_name }
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.market_collector_alert_topic_arn]
}

resource "aws_cloudwatch_metric_alarm" "market_edition_delivery" {
  count               = local.market_incidents_configured ? 1 : 0
  alarm_name          = "coppersushi-market-edition-delivery-failed"
  alarm_description   = "EventBridge could not deliver a new market edition event. Inspect the rule target and the market dead-letter queue."
  namespace           = "AWS/Events"
  metric_name         = "FailedInvocations"
  dimensions          = { RuleName = aws_cloudwatch_event_rule.market_edition[0].name }
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.market_collector_alert_topic_arn]
}
