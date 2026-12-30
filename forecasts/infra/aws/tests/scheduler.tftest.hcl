mock_provider "aws" {
  mock_data "aws_cloudcontrolapi_resource" {
    defaults = {
      properties = jsonencode({
        Description = "forecast-settings-sha256:${sha256("{\"archive_bucket\":\"forecast-test-archive\",\"bucket\":\"forecast-test-operations\",\"publication_time\":\"11:15\",\"replay\":null}")}"
      })
    }
  }

  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }

  mock_data "aws_availability_zones" {
    defaults = { names = ["eu-west-1a", "eu-west-1b"], zone_ids = ["euw1-az1", "euw1-az2"] }
  }

  mock_resource "aws_s3_bucket" {
    defaults = { id = "forecast-test-operations" }
  }

  mock_resource "aws_batch_compute_environment" {
    defaults = { arn = "arn:aws:batch:eu-west-1:123456789012:compute-environment/test" }
  }

  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/test" }
  }

  mock_resource "aws_sqs_queue" {
    defaults = { arn = "arn:aws:sqs:eu-west-1:123456789012:test" }
  }
}

override_data {
  target          = data.aws_s3_object.live_settings[0]
  override_during = plan
  values = {
    body_base64 = base64encode("{\"archive_bucket\":\"forecast-test-archive\",\"bucket\":\"forecast-test-operations\",\"publication_time\":\"11:15\",\"replay\":null}")
  }
}

variables {
  market_archive_bucket = "forecast-test-archive"
  live_config_pin = {
    bucket     = "forecast-test-operations"
    key        = "inputs/${sha256("{\"archive_bucket\":\"forecast-test-archive\",\"bucket\":\"forecast-test-operations\",\"publication_time\":\"11:15\",\"replay\":null}")}/settings.json"
    sha256     = sha256("{\"archive_bucket\":\"forecast-test-archive\",\"bucket\":\"forecast-test-operations\",\"publication_time\":\"11:15\",\"replay\":null}")
    version_id = "settings-version"
  }
  live_workflow_versions = {
    monthly_fit_arn = "arn:aws:states:eu-west-1:123456789012:stateMachine:DeLuMonthlyFit:3"
    daily_issue_arn = "arn:aws:states:eu-west-1:123456789012:stateMachine:DeLuDailyIssue:7"
  }
}

run "bootstrap_without_live_pin" {
  command = apply

  variables {
    live_config_pin        = null
    live_workflow_versions = null
  }

  assert {
    condition = (
      length(data.aws_s3_object.live_settings) == 0 &&
      length(aws_s3_object.observatory_schedule) == 0 &&
      toset(keys(aws_scheduler_schedule.forecast)) == toset(["daily-issue", "monthly-fit"]) &&
      alltrue([for schedule in aws_scheduler_schedule.forecast : schedule.state == "DISABLED"])
    )
    error_message = "Replay infrastructure may be provisioned without a live settings pin or active schedules."
  }

  assert {
    condition = (
      alltrue([for statement in jsondecode(aws_iam_role_policy.observatory_editions.policy).Statement :
        statement.Resource == "${local.market_arn}/data/forecasts/editions/????-??-??.json" &&
        (try(statement.Condition.StringEquals["s3:if-none-match"] == "*", false) ||
        try(statement.Condition.Null["s3:if-match"] == "false", false))
      if statement.Action == "s3:PutObject"]) &&
      anytrue([for statement in jsondecode(aws_iam_role_policy.observatory_editions.policy).Statement :
        try(contains(statement.Resource, "${local.market_arn}/market-data/editions/v1/*") &&
        contains(statement.Resource, "${local.market_arn}/market-data/attempts/*"), false)
      if statement.Action == "s3:GetObject"])
    )
    error_message = "The witness must read archived editions and receipts and conditionally write only dated public editions."
  }

}

run "reject_activation_without_live_pin" {
  command = plan

  variables {
    live_config_pin        = null
    live_workflow_versions = null
    schedules_enabled      = true
  }

  expect_failures = [aws_scheduler_schedule.forecast]
}

run "reject_unversioned_pin" {
  command = plan

  variables {
    live_workflow_versions = null
    live_config_pin = {
      bucket     = "forecast-test-operations"
      key        = "inputs/${sha256("settings")}/settings.json"
      sha256     = sha256("settings")
      version_id = "null"
    }
  }

  expect_failures = [var.live_config_pin]
}

run "reject_wrong_pin_bucket" {
  command = plan

  variables {
    live_workflow_versions = null
    live_config_pin = {
      bucket     = "some-other-bucket"
      key        = "inputs/${sha256("settings")}/settings.json"
      sha256     = sha256("settings")
      version_id = "settings-version"
    }
  }

  expect_failures = [data.aws_s3_object.live_settings[0]]
}

run "reject_content_digest_mismatch" {
  command = plan

  variables {
    live_workflow_versions = null
    live_config_pin = {
      bucket     = "forecast-test-operations"
      key        = "inputs/${sha256("settings")}/settings.json"
      sha256     = sha256("settings")
      version_id = "settings-version"
    }
  }

  expect_failures = [data.aws_s3_object.live_settings[0]]
}

run "reject_replay_settings" {
  command = plan

  variables {
    live_workflow_versions = null
    live_config_pin = {
      bucket     = "forecast-test-operations"
      key        = "inputs/${sha256("{\"archive_bucket\":\"forecast-test-archive\",\"bucket\":\"forecast-test-operations\",\"publication_time\":\"11:15\",\"replay\":\"parity\"}")}/settings.json"
      sha256     = sha256("{\"archive_bucket\":\"forecast-test-archive\",\"bucket\":\"forecast-test-operations\",\"publication_time\":\"11:15\",\"replay\":\"parity\"}")
      version_id = "replay-version"
    }
  }

  override_data {
    target          = data.aws_s3_object.live_settings[0]
    override_during = plan
    values = {
      body_base64 = base64encode("{\"archive_bucket\":\"forecast-test-archive\",\"bucket\":\"forecast-test-operations\",\"publication_time\":\"11:15\",\"replay\":\"parity\"}")
    }
  }

  expect_failures = [data.aws_s3_object.live_settings[0]]
}

run "reject_activation_without_workflow_versions" {
  command = plan

  variables {
    live_workflow_versions = null
    schedules_enabled      = true
  }

  expect_failures = [aws_scheduler_schedule.forecast]
}

run "reject_workflow_alias" {
  command = plan

  variables {
    live_workflow_versions = {
      monthly_fit_arn = "arn:aws:states:eu-west-1:123456789012:stateMachine:DeLuMonthlyFit:PROD"
      daily_issue_arn = "arn:aws:states:eu-west-1:123456789012:stateMachine:DeLuDailyIssue:7"
    }
  }

  expect_failures = [data.aws_cloudcontrolapi_resource.live_workflow["monthly"]]
}

run "reject_workflow_for_different_pin" {
  command = plan

  override_data {
    target          = data.aws_cloudcontrolapi_resource.live_workflow["daily"]
    override_during = plan
    values = {
      properties = jsonencode({ Description = "forecast-settings-sha256:${sha256("different live settings")}" })
    }
  }

  expect_failures = [data.aws_cloudcontrolapi_resource.live_workflow["daily"]]
}

run "release_pin_sets_all_schedule_targets" {
  command = plan

  variables {
    schedules_enabled = true
  }

  assert {
    condition = (
      data.aws_s3_object.live_settings[0].version_id == var.live_config_pin.version_id &&
      jsondecode(aws_s3_object.observatory_schedule[0].content).publication_time == "11:15" &&
      aws_scheduler_schedule.forecast["overdue-check"].schedule_expression == "cron(15 11 * * ? *)" &&
      aws_scheduler_schedule.forecast["monthly-fit"].schedule_expression == "cron(0 11 L * ? *)" &&
      aws_scheduler_schedule.forecast["daily-issue"].schedule_expression == "cron(0 11 * * ? *)"
    )
    error_message = "The deadline cron must come from the exact S3 version and preserve the production workflow times."
  }

  assert {
    condition = alltrue([
      for schedule in aws_scheduler_schedule.forecast :
      schedule.state == "ENABLED" && schedule.schedule_expression_timezone == "Europe/Berlin" &&
      schedule.target[0].arn == (schedule.name == "monthly-fit" ? var.live_workflow_versions.monthly_fit_arn : var.live_workflow_versions.daily_issue_arn) &&
      strcontains(schedule.target[0].input, "<aws.scheduler.scheduled-time>") &&
      jsondecode(jsondecode(schedule.target[0].input).Parameters).config_pin == jsonencode(var.live_config_pin) &&
      jsondecode(jsondecode(schedule.target[0].input).Parameters).scheduled_live == "yes" &&
      try(jsondecode(jsondecode(schedule.target[0].input).Parameters).check_only, "no") == (schedule.name == "overdue-check" ? "yes" : "no")
    ])
    error_message = "All schedules must target their numbered workflow versions and pass the live pin explicitly, including when Metaflow supplies a different default."
  }
}
