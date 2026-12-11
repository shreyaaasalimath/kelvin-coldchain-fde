# Plan-level tests with mocked providers: exercise the full resource graph per environment with no AWS
# credentials and no cost.  Run: terraform init -backend=false && terraform test
mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-1a", "us-east-1b"], zone_ids = ["use1-az1", "use1-az2"] }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}
mock_provider "random" {}

run "prod_is_hardened" {
  command = plan
  variables {
    region                = "us-east-1"
    env                   = "prod"
    customer              = "northwind"
    vpc_cidr              = "10.42.0.0/16"
    azs                   = ["us-east-1a", "us-east-1b"]
    allowed_ingress_cidrs = ["203.0.113.0/24"]
    db_instance_class     = "db.t4g.large"
    redis_node_type       = "cache.t4g.small"
    image_tag             = "test"
    api_count             = 2
    worker_count          = 2
    log_retention_days    = 365
    acm_certificate_arn   = "arn:aws:acm:us-east-1:000000000000:certificate/test"
  }
  assert {
    condition     = aws_db_instance.pg.multi_az && aws_db_instance.pg.deletion_protection && aws_db_instance.pg.storage_encrypted
    error_message = "prod RDS must be Multi-AZ, deletion-protected and encrypted"
  }
  assert {
    condition     = aws_db_instance.pg.backup_retention_period == 30
    error_message = "prod backups must be kept 30 days"
  }
  assert {
    condition     = aws_elasticache_replication_group.redis.transit_encryption_enabled && aws_elasticache_replication_group.redis.at_rest_encryption_enabled
    error_message = "Redis must be encrypted in transit and at rest"
  }
  assert {
    condition     = alltrue([for s in aws_ecs_service.svc : s.deployment_circuit_breaker[0].rollback])
    error_message = "every ECS service must auto-roll back failed deployments"
  }
  assert {
    condition     = !contains(aws_security_group.alb.ingress[*].cidr_blocks[0], "0.0.0.0/0")
    error_message = "ALB must not be open to the internet"
  }
  assert {
    condition     = aws_lb_listener.https.ssl_policy == "ELBSecurityPolicy-TLS13-1-2-2021-06"
    error_message = "ALB must enforce the TLS 1.3 policy"
  }
  assert {
    condition     = length(aws_vpc_endpoint.interface) == 4
    error_message = "prod reaches AWS APIs through private endpoints"
  }
  assert {
    condition     = !contains(flatten([for e in aws_security_group.app.egress : e.cidr_blocks if e.protocol == "-1"]), "0.0.0.0/0")
    error_message = "app tasks must not have all-ports egress to the internet"
  }
  assert {
    condition     = alltrue([for r in aws_ecr_repository.repo : r.image_tag_mutability == "IMMUTABLE"])
    error_message = "image tags must be immutable (rollback relies on it)"
  }
}

run "dev_is_cheap" {
  command = plan
  variables {
    region                = "us-east-1"
    env                   = "dev"
    customer              = "northwind"
    vpc_cidr              = "10.40.0.0/16"
    azs                   = ["us-east-1a", "us-east-1b"]
    allowed_ingress_cidrs = ["203.0.113.0/24"]
    db_instance_class     = "db.t4g.micro"
    redis_node_type       = "cache.t4g.micro"
    image_tag             = "test"
    api_count             = 1
    worker_count          = 1
    log_retention_days    = 30
    acm_certificate_arn   = "arn:aws:acm:us-east-1:000000000000:certificate/test"
    enable_vpc_endpoints  = false
  }
  assert {
    condition     = !aws_db_instance.pg.multi_az && aws_elasticache_replication_group.redis.num_cache_clusters == 1
    error_message = "dev should not pay for HA"
  }
  assert {
    condition     = length(aws_vpc_endpoint.interface) == 0 && length(aws_vpc_endpoint.s3) == 0
    error_message = "dev skips paid VPC endpoints"
  }
}

run "rejects_unknown_env" {
  command = plan
  variables {
    region                = "us-east-1"
    env                   = "qa"
    customer              = "northwind"
    vpc_cidr              = "10.40.0.0/16"
    azs                   = ["us-east-1a"]
    allowed_ingress_cidrs = ["203.0.113.0/24"]
    db_instance_class     = "db.t4g.micro"
    redis_node_type       = "cache.t4g.micro"
    image_tag             = "test"
    api_count             = 1
    worker_count          = 1
    log_retention_days    = 30
    acm_certificate_arn   = "x"
  }
  expect_failures = [var.env]
}
