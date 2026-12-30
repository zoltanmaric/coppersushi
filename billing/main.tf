terraform {
  backend "local" {}
  required_version = ">= 1.5.0, < 2.0.0"

  required_providers {
    archive = {
      source  = "hashicorp/archive"
      version = "2.8.1"
    }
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

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "Supply a 12-digit AWS account ID."
  }
}

variable "budget_name" {
  type        = string
  description = "Name of the existing AWS Budget."
  nullable    = false

  validation {
    condition     = can(regex("^[^*?,]+$", var.budget_name))
    error_message = "Supply a budget name without asterisks, question marks or commas."
  }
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
