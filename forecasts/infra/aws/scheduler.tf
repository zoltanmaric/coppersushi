variable "live_config_pin" {
  type = object({
    bucket     = string
    key        = string
    version_id = string
    sha256     = string
  })
  default     = null
  description = "Immutable production settings pin emitted by forecasts.operations.stage."

  validation {
    condition = var.live_config_pin == null || try(
      trimspace(var.live_config_pin.bucket) != "" &&
      trimspace(var.live_config_pin.version_id) != "" &&
      var.live_config_pin.version_id != "null" &&
      can(regex("^[0-9a-f]{64}$", var.live_config_pin.sha256)) &&
      var.live_config_pin.key == "inputs/${var.live_config_pin.sha256}/settings.json",
      false
    )
    error_message = "Supply a staged settings pin with a bucket, immutable S3 version, and SHA-256 matching the settings key."
  }
}

variable "live_workflow_versions" {
  type = object({
    monthly_fit_arn = string
    daily_issue_arn = string
  })
  default     = null
  description = "The two immutable state machine versions published for the live settings pin."
}

variable "schedules_enabled" {
  type        = bool
  default     = false
  description = "Enable all forecast schedules after the live rollout checks."
}

data "aws_s3_object" "live_settings" {
  count = var.live_config_pin == null ? 0 : 1

  bucket        = var.live_config_pin.bucket
  key           = var.live_config_pin.key
  version_id    = var.live_config_pin.version_id
  download_body = true

  lifecycle {
    precondition {
      condition     = var.live_config_pin.bucket == aws_s3_bucket.operations.id
      error_message = "Stage the live settings in this Terraform deployment's operations bucket."
    }

    postcondition {
      condition = try(
        self.version_id == var.live_config_pin.version_id &&
        sha256(base64decode(self.body_base64)) == var.live_config_pin.sha256,
        false
      )
      error_message = "The S3 settings version or SHA-256 does not match the live configuration pin."
    }

    postcondition {
      condition = try(
        jsondecode(base64decode(self.body_base64)).replay == null &&
        jsondecode(base64decode(self.body_base64)).bucket == var.live_config_pin.bucket &&
        jsondecode(base64decode(self.body_base64)).archive_bucket == var.market_archive_bucket &&
        can(regex("^(1[1-9]|2[0-3]):[0-5][0-9]$", jsondecode(base64decode(self.body_base64)).publication_time)),
        false
      )
      error_message = "The pinned settings must select live mode, this operations bucket, the configured market archive, and a Berlin publication time from 11:00 to 23:59."
    }
  }
}

data "aws_cloudcontrolapi_resource" "live_workflow" {
  for_each = local.live_workflows

  type_name  = "AWS::StepFunctions::StateMachineVersion"
  identifier = each.value.version_arn

  lifecycle {
    precondition {
      condition     = var.live_config_pin != null
      error_message = "Supply the live settings pin alongside its workflow versions."
    }

    precondition {
      condition = try(
        startswith(each.value.version_arn, "${each.value.base_arn}:") &&
        can(regex("^[1-9][0-9]*$", trimprefix(each.value.version_arn, "${each.value.base_arn}:"))),
        false
      )
      error_message = "The scheduled workflow must be a numbered version of ${each.value.base_arn}."
    }

    postcondition {
      condition = try(
        jsondecode(self.properties).Description == "forecast-settings-sha256:${var.live_config_pin.sha256}",
        false
      )
      error_message = "Workflow version ${self.identifier} was not published for this live configuration pin."
    }
  }
}

locals {
  live_workflows = var.live_workflow_versions == null ? {} : {
    monthly = {
      base_arn    = local.monthly_arn
      version_arn = var.live_workflow_versions.monthly_fit_arn
    }
    daily = {
      base_arn    = local.daily_arn
      version_arn = var.live_workflow_versions.daily_issue_arn
    }
  }
  monthly_target = var.live_workflow_versions == null ? local.monthly_arn : data.aws_cloudcontrolapi_resource.live_workflow["monthly"].identifier
  daily_target   = var.live_workflow_versions == null ? local.daily_arn : data.aws_cloudcontrolapi_resource.live_workflow["daily"].identifier
  live_settings  = var.live_config_pin == null ? null : jsondecode(base64decode(data.aws_s3_object.live_settings[0].body_base64))
  scheduler_parameters = merge(
    { scheduled_at = "SCHEDULER_SCHEDULED_TIME", scheduled_live = "yes" },
    var.live_config_pin == null ? {} : { config_pin = jsonencode(var.live_config_pin) }
  )
  deadline_hours   = var.live_config_pin == null ? null : tonumber(split(":", local.live_settings.publication_time)[0])
  deadline_minutes = var.live_config_pin == null ? null : tonumber(split(":", local.live_settings.publication_time)[1])
  schedules = merge({
    monthly-fit = {
      expression = "cron(0 11 L * ? *)"
      workflow   = local.monthly_target
      parameters = local.scheduler_parameters
    }
    daily-issue = {
      expression = "cron(0 11 * * ? *)"
      workflow   = local.daily_target
      parameters = local.scheduler_parameters
    }
    }, var.live_config_pin == null ? {} : {
    overdue-check = {
      expression = "cron(${local.deadline_minutes} ${local.deadline_hours} * * ? *)"
      workflow   = local.daily_target
      parameters = merge(local.scheduler_parameters, { check_only = "yes" })
    }
  })
}

resource "aws_s3_object" "observatory_schedule" {
  count = var.live_config_pin == null ? 0 : 1

  bucket        = var.market_archive_bucket
  key           = "data/forecasts/editions/schedule.json"
  content       = jsonencode({ publication_time = local.live_settings.publication_time })
  content_type  = "application/json"
  cache_control = "no-cache"
}

resource "aws_scheduler_schedule_group" "forecast" {
  name = local.name
}

resource "aws_sqs_queue" "scheduler" {
  name                      = "${local.name}-schedule-failures"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_iam_role" "scheduler" {
  name = "${local.name}-scheduler"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = local.account }
        ArnEquals    = { "aws:SourceArn" = aws_scheduler_schedule_group.forecast.arn }
      }
    }]
  })
}

resource "aws_iam_role_policy" "scheduler" {
  role = aws_iam_role.scheduler.name
  name = "start-forecast-workflows"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [
        {
          Effect   = "Allow"
          Action   = "sqs:SendMessage"
          Resource = aws_sqs_queue.scheduler.arn
        }
      ],
      [
        for name, version in data.aws_cloudcontrolapi_resource.live_workflow : {
          Effect   = "Allow"
          Action   = "states:StartExecution"
          Resource = local.live_workflows[name].base_arn
          Condition = {
            "ForAnyValue:StringEquals" = {
              "states:StateMachineQualifier" = trimprefix(version.identifier, "${local.live_workflows[name].base_arn}:")
            }
          }
        }
      ]
    )
  })
}

resource "aws_scheduler_schedule" "forecast" {
  for_each = local.schedules

  name                         = each.key
  group_name                   = aws_scheduler_schedule_group.forecast.name
  schedule_expression          = each.value.expression
  schedule_expression_timezone = "Europe/Berlin"
  state                        = var.schedules_enabled ? "ENABLED" : "DISABLED"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = each.value.workflow
    role_arn = aws_iam_role.scheduler.arn
    # Insert the token after JSON encoding so Scheduler sees literal angle brackets.
    input = replace(
      jsonencode({ Parameters = jsonencode(each.value.parameters) }),
      "SCHEDULER_SCHEDULED_TIME",
      "<aws.scheduler.scheduled-time>",
    )

    dead_letter_config {
      arn = aws_sqs_queue.scheduler.arn
    }

    retry_policy {
      maximum_event_age_in_seconds = 900
      maximum_retry_attempts       = 3
    }
  }

  lifecycle {
    precondition {
      condition     = !var.schedules_enabled || (var.live_config_pin != null && var.live_workflow_versions != null)
      error_message = "Supply the live configuration pin and its published workflow versions before enabling schedules."
    }
  }

  depends_on = [aws_iam_role_policy.scheduler]
}
