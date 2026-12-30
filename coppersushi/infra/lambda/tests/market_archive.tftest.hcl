mock_provider "aws" {
  mock_resource "aws_lambda_function" {
    override_during = plan
    defaults = {
      arn = "arn:aws:lambda:eu-central-1:123456789012:function:coppersushi-trial-market-electricity_maps"
    }
  }
}
mock_provider "aws" { alias = "certificate" }

variables {
  profile                          = "mock"
  market_collector_image_uri       = "123456789012.dkr.ecr.eu-west-1.amazonaws.com/market@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  market_collector_alert_topic_arn = "arn:aws:sns:eu-west-1:123456789012:market"
}

run "curves_require_opt_in" {
  command = plan
  assert {
    condition     = toset(keys(aws_scheduler_schedule.market_archive)) == toset(["entsoe", "electricity_maps", "smard", "jao"])
    error_message = "The existing publishers must run independently while EPEX is disabled."
  }
}

run "publisher_ticks" {
  command = plan
  variables {
    producer_image_uri        = "123456789012.dkr.ecr.eu-west-1.amazonaws.com/market@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    enable_epex_curves        = true
    route_market_incidents    = true
    market_incident_image_uri = "123456789012.dkr.ecr.eu-west-1.amazonaws.com/market@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  }
  assert {
    condition     = length(aws_cloudwatch_event_rule.entsoe_alert[0].event_pattern) <= 2048
    error_message = "Five unfiltered publishers must fit the EventBridge rule quota."
  }
  assert {
    condition = length(aws_scheduler_schedule.market_archive) == 5 && alltrue([
      for publisher, tick in aws_scheduler_schedule.market_archive :
      tick.schedule_expression_timezone == "Europe/Berlin" &&
      tick.schedule_expression == "cron(10,25,40,55 * * * ? *)" &&
      jsondecode(tick.target[0].input) == {
        publisher      = publisher
        scheduled_at   = "<aws.scheduler.scheduled-time>"
        scheduled_poll = true
      } && strcontains(tick.target[0].input, "<aws.scheduler.scheduled-time>")
    ])
    error_message = "Each publisher needs an independent 15-minute tick, including 12:55, with the original Scheduler timestamp."
  }
  assert {
    condition     = strcontains(jsondecode(aws_sfn_state_machine.publication[0].definition).States.WaitForAttribution.Seconds, "? 3600 : 900 %}")
    error_message = "The shared cadence must preserve the partial attribution wait and the later hourly fallback."
  }
  assert {
    condition = (
      contains(keys(aws_cloudwatch_metric_alarm.entsoe_delivery), "epex_destination") &&
      contains(local.market_incident_read_prefixes, "market-data/curve-points/v1/")
    )
    error_message = "EPEX needs destination monitoring and incident evidence."
  }
}
