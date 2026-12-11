variable "region" { type = string }
variable "env" {
  type = string
  validation {
    condition     = contains(["dev", "staging", "prod"], var.env)
    error_message = "env must be dev, staging or prod"
  }
}
variable "customer" { type = string }
variable "vpc_cidr" { type = string }
variable "azs" { type = list(string) }
variable "allowed_ingress_cidrs" { type = list(string) }
variable "db_instance_class" { type = string }
variable "redis_node_type" { type = string }
variable "image_tag" { type = string }
variable "api_count" { type = number }
variable "worker_count" { type = number }
variable "log_retention_days" { type = number }
variable "acm_certificate_arn" { type = string }
variable "alb_internal" {
  type        = bool
  default     = false
  description = "true = ALB only reachable inside the VPC / over the customer's VPN"
}
variable "app_https_egress_cidrs" {
  type        = list(string)
  default     = ["0.0.0.0/0"]
  description = "HTTPS egress for LLM APIs and customer endpoints; narrow to known ranges or an egress proxy where possible"
}
variable "enable_vpc_endpoints" {
  type        = bool
  default     = true
  description = "Private endpoints for ECR, Logs, Secrets Manager, S3 (~$60/month for 4 interface endpoints x 2 AZs); off in dev to save cost"
}
