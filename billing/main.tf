terraform {
  backend "local" {}
  required_version = ">= 1.5.0, < 2.0.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.70.0"
    }
  }
}

variable "account_id" {
  type        = string
  description = "AWS account that owns the existing budget."
  nullable    = false
}

variable "budget_name" {
  type        = string
  description = "Name of the existing AWS Budget."
  nullable    = false
}

variable "recipient_email" {
  type        = string
  description = "Existing email recipient for all budget notifications."
  sensitive   = true
  nullable    = false
}

provider "aws" {
  region              = "us-east-1"
  allowed_account_ids = [var.account_id]
}

locals {
  # The AWS provider imports notification sets without sensitivity metadata.
  # Match that representation to avoid an update on import. Keep plans private.
  recipient_email = nonsensitive(var.recipient_email)
}

resource "aws_budgets_budget" "monthly_cost" {
  account_id        = var.account_id
  name              = var.budget_name
  budget_type       = "COST"
  limit_amount      = "30"
  limit_unit        = "USD"
  time_unit         = "MONTHLY"
  time_period_start = "2024-08-01_00:00"
  time_period_end   = "2087-06-15_00:00"

  cost_types {
    include_credit             = false
    include_discount           = true
    include_other_subscription = true
    include_recurring          = true
    include_refund             = false
    include_subscription       = true
    include_support            = true
    include_tax                = false
    include_upfront            = true
    use_amortized              = false
    use_blended                = false
  }

  notification {
    notification_type          = "ACTUAL"
    comparison_operator        = "GREATER_THAN"
    threshold                  = 85
    threshold_type             = "PERCENTAGE"
    subscriber_email_addresses = [local.recipient_email]
  }

  notification {
    notification_type          = "ACTUAL"
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    subscriber_email_addresses = [local.recipient_email]
  }

  notification {
    notification_type          = "FORECASTED"
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    subscriber_email_addresses = [local.recipient_email]
  }

  lifecycle {
    prevent_destroy = true
  }
}

variable "validation_queue_name" {
  description = "Existing validation queue in eu-west-1, supplied in private tfvars."
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("^[A-Za-z0-9_-]{1,128}$", var.validation_queue_name)) && var.validation_queue_name != "coppersushi-forecast-operations"
    error_message = "Supply a distinct Batch validation queue name."
  }
}

resource "aws_cloudformation_stack" "batch_guard" {
  name          = "monthly-batch-guard"
  capabilities  = ["CAPABILITY_IAM"]
  template_body = file("${path.module}/guard.yaml")

  parameters = {
    BudgetName = aws_budgets_budget.monthly_cost.name
    QueueArns = join(",", [
      for name in ["coppersushi-forecast-operations", var.validation_queue_name] :
      "arn:aws:batch:eu-west-1:${var.account_id}:job-queue/${name}"
    ])
  }
}
