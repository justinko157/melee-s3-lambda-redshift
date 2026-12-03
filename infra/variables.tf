variable "region" {
  type    = string
  default = "us-east-1"
}

variable "project" {
  description = "Name prefix for every resource."
  type        = string
  default     = "melee"
}

variable "schedule_expression" {
  description = "When EventBridge Scheduler invokes the extract Lambda. Use e.g. rate(10 minutes) to watch it fire during a session."
  type        = string
  default     = "cron(0 6 * * ? *)"
}

variable "base_capacity" {
  description = "Redshift Serverless base RPUs (8 is the minimum)."
  type        = number
  default     = 8
}

variable "max_tournaments" {
  description = "Cap on tournaments per extract run, so a run finishes well inside Lambda's 15 minutes."
  type        = number
  default     = 25
}

variable "load_reserved_concurrency" {
  description = "Reserved concurrency for the load Lambda. Set to 1 once your account's concurrency limit is above 10; null leaves it unreserved."
  type        = number
  default     = null
  nullable    = true
}
