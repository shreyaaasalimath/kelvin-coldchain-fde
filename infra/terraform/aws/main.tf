# Kelvin on AWS (Northwind deployment). ECS Fargate + RDS Postgres + ElastiCache Redis + ALB.
# STATUS: written for review; parsed with python-hcl2 in CI. `terraform validate/plan/apply` NOT run in the
# build sandbox (Terraform binary download blocked). Applying this creates billable resources — see cost analysis.

terraform {
  required_version = ">= 1.9"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 6.0" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
  backend "s3" {} # bucket/key/region/dynamodb_table supplied per env via -backend-config
}

provider "aws" {
  region = var.region
  default_tags { tags = { app = "kelvin", env = var.env, customer = var.customer, managed_by = "terraform" } }
}

locals { name = "kelvin-${var.customer}-${var.env}" }

module "vpc" {
  source             = "terraform-aws-modules/vpc/aws"
  version            = "~> 6.0"
  name               = local.name
  cidr               = var.vpc_cidr
  azs                = var.azs
  public_subnets     = [for i, _ in var.azs : cidrsubnet(var.vpc_cidr, 8, i)]
  private_subnets    = [for i, _ in var.azs : cidrsubnet(var.vpc_cidr, 8, i + 10)]
  database_subnets   = [for i, _ in var.azs : cidrsubnet(var.vpc_cidr, 8, i + 20)]
  enable_nat_gateway = true
  single_nat_gateway = var.env != "prod"
}

# ---------------------------------------------------------------- security groups (least privilege)
resource "aws_security_group" "alb" {
  name   = "${local.name}-alb"
  vpc_id = module.vpc.vpc_id
  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = var.allowed_ingress_cidrs # customer corporate egress ranges, not 0.0.0.0/0
  }
}

# ALB may only talk to the app tasks (separate rule resources avoid an SG dependency cycle).
resource "aws_vpc_security_group_egress_rule" "alb_to_app" {
  security_group_id            = aws_security_group.alb.id
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 3000
  to_port                      = 8000
}

resource "aws_security_group" "app" {
  name   = "${local.name}-app"
  vpc_id = module.vpc.vpc_id
  ingress {
    from_port       = 3000
    to_port         = 8000
    protocol        = "tcp"
    security_groups = [aws_security_group.alb.id]
  }
  egress {
    description = "Postgres, Redis and VPC endpoints inside the VPC"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = [var.vpc_cidr]
  }
  egress {
    description = "HTTPS only, for hosted LLM APIs and customer ERP/QMS endpoints (AWS APIs use VPC endpoints)"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = var.app_https_egress_cidrs #trivy:ignore:AWS-0104 LLM API IPs are not stable; narrow via var or an egress proxy
  }
}

# Private paths to AWS APIs: keeps ECR/Secrets/Logs traffic off the NAT gateway (security + NAT cost).
resource "aws_security_group" "endpoints" {
  name   = "${local.name}-endpoints"
  vpc_id = module.vpc.vpc_id
  ingress {
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
}

resource "aws_vpc_endpoint" "interface" {
  for_each            = var.enable_vpc_endpoints ? toset(["ecr.api", "ecr.dkr", "logs", "secretsmanager"]) : toset([])
  vpc_id              = module.vpc.vpc_id
  service_name        = "com.amazonaws.${var.region}.${each.key}"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = module.vpc.private_subnets
  security_group_ids  = [aws_security_group.endpoints.id]
  private_dns_enabled = true
}

resource "aws_vpc_endpoint" "s3" {
  count             = var.enable_vpc_endpoints ? 1 : 0
  vpc_id            = module.vpc.vpc_id
  service_name      = "com.amazonaws.${var.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = module.vpc.private_route_table_ids
}

resource "aws_security_group" "data" {
  name   = "${local.name}-data"
  vpc_id = module.vpc.vpc_id
  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
  ingress {
    from_port       = 6379
    to_port         = 6379
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
}

# ---------------------------------------------------------------- data stores (encrypted at rest + in transit)
resource "random_password" "db" {
  length  = 32
  special = false
}

resource "aws_db_instance" "pg" {
  identifier                   = local.name
  engine                       = "postgres"
  engine_version               = "16"
  instance_class               = var.db_instance_class
  allocated_storage            = 50
  storage_encrypted            = true
  username                     = "kelvin_master"
  password                     = random_password.db.result
  db_subnet_group_name         = module.vpc.database_subnet_group_name
  vpc_security_group_ids       = [aws_security_group.data.id]
  multi_az                     = var.env == "prod"
  backup_retention_period      = var.env == "prod" ? 30 : 7
  deletion_protection          = var.env == "prod"
  skip_final_snapshot          = var.env != "prod"
  performance_insights_enabled = true
  parameter_group_name         = aws_db_parameter_group.pg.name
}

resource "aws_db_parameter_group" "pg" {
  name   = "${local.name}-pg16"
  family = "postgres16"
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
}

resource "aws_elasticache_replication_group" "redis" {
  replication_group_id       = local.name
  description                = "kelvin cache / pubsub / rate limits"
  engine                     = "redis"
  node_type                  = var.redis_node_type
  num_cache_clusters         = var.env == "prod" ? 2 : 1
  automatic_failover_enabled = var.env == "prod"
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  subnet_group_name          = aws_elasticache_subnet_group.redis.name
  security_group_ids         = [aws_security_group.data.id]
}

resource "aws_elasticache_subnet_group" "redis" {
  name       = local.name
  subnet_ids = module.vpc.private_subnets
}

# ---------------------------------------------------------------- secrets (never in images or tfvars)
resource "aws_secretsmanager_secret" "app" {
  name = "${local.name}/app"
}
# Values (JWT/OIDC config, DB app-role password, LLM keys, webhook HMAC) are set out-of-band by the
# customer's security team: `aws secretsmanager put-secret-value --secret-id ...`.

# ---------------------------------------------------------------- container registry + ECS
resource "aws_ecr_repository" "repo" {
  for_each             = toset(["api", "web"])
  name                 = "${local.name}-${each.key}"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration { scan_on_push = true }
}

resource "aws_ecs_cluster" "this" {
  name = local.name
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/ecs/${local.name}"
  retention_in_days = var.log_retention_days
}

resource "aws_iam_role" "task_exec" {
  name = "${local.name}-exec"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "sts:AssumeRole",
  Principal = { Service = "ecs-tasks.amazonaws.com" } }] })
}

resource "aws_iam_role_policy_attachment" "exec" {
  role       = aws_iam_role.task_exec.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "read_secret" {
  name = "read-app-secret"
  role = aws_iam_role.task_exec.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = ["secretsmanager:GetSecretValue"],
  Resource = [aws_secretsmanager_secret.app.arn] }] })
}

locals {
  common_env = [
    { name = "KELVIN_ENV", value = var.env },
    { name = "KELVIN_ALLOW_DEV_LOGIN", value = "false" },
    { name = "KELVIN_REDIS_URL", value = "rediss://${aws_elasticache_replication_group.redis.primary_endpoint_address}:6379/0" },
  ]
  secrets = [for k in ["KELVIN_DATABASE_URL", "KELVIN_ADMIN_DATABASE_URL", "KELVIN_JWKS_URL", "KELVIN_JWT_ISSUER",
    "KELVIN_JWT_AUDIENCE", "KELVIN_WEBHOOK_HMAC_SECRET", "KELVIN_ANTHROPIC_API_KEY"] :
  { name = k, valueFrom = "${aws_secretsmanager_secret.app.arn}:${k}::" }]
  services = {
    api    = { image = "${aws_ecr_repository.repo["api"].repository_url}:${var.image_tag}", port = 8000, cmd = null, cpu = 512, mem = 1024, count = var.api_count }
    worker = { image = "${aws_ecr_repository.repo["api"].repository_url}:${var.image_tag}", port = null, cmd = ["python", "-m", "kelvin.worker"], cpu = 512, mem = 1024, count = var.worker_count }
    web    = { image = "${aws_ecr_repository.repo["web"].repository_url}:${var.image_tag}", port = 3000, cmd = null, cpu = 256, mem = 512, count = 2 }
  }
}

resource "aws_ecs_task_definition" "svc" {
  for_each                 = local.services
  family                   = "${local.name}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu
  memory                   = each.value.mem
  execution_role_arn       = aws_iam_role.task_exec.arn
  container_definitions = jsonencode([{
    name                   = each.key, image = each.value.image, essential = true, command = each.value.cmd
    portMappings           = each.value.port == null ? [] : [{ containerPort = each.value.port }]
    environment            = local.common_env, secrets = each.key == "web" ? [] : local.secrets
    readonlyRootFilesystem = each.key != "web", user = "10001" # Next.js writes its cache
    logConfiguration = { logDriver = "awslogs", options = { "awslogs-group" = aws_cloudwatch_log_group.app.name,
    "awslogs-region" = var.region, "awslogs-stream-prefix" = each.key } }
  }])
}

resource "aws_ecs_service" "svc" {
  for_each        = local.services
  name            = each.key
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.svc[each.key].arn
  desired_count   = each.value.count
  launch_type     = "FARGATE"
  network_configuration {
    subnets         = module.vpc.private_subnets
    security_groups = [aws_security_group.app.id]
  }
  # Rolling deploy with automatic rollback when new tasks fail health checks.
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  dynamic "load_balancer" {
    for_each = each.value.port == null ? [] : [1]
    content {
      target_group_arn = aws_lb_target_group.tg[each.key].arn
      container_name   = each.key
      container_port   = each.value.port
    }
  }
}

resource "aws_appautoscaling_target" "api" {
  max_capacity       = 8
  min_capacity       = var.api_count
  resource_id        = "service/${aws_ecs_cluster.this.name}/${aws_ecs_service.svc["api"].name}"
  scalable_dimension = "ecs:service:DesiredCount"
  service_namespace  = "ecs"
}

resource "aws_appautoscaling_policy" "api_cpu" {
  name               = "api-cpu"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.api.resource_id
  scalable_dimension = aws_appautoscaling_target.api.scalable_dimension
  service_namespace  = aws_appautoscaling_target.api.service_namespace
  target_tracking_scaling_policy_configuration {
    target_value = 60
    predefined_metric_specification { predefined_metric_type = "ECSServiceAverageCPUUtilization" }
  }
}

# ---------------------------------------------------------------- load balancer (TLS only)
# Accepted risk: internet-facing by default for remote QA users; ingress is limited to allowed_ingress_cidrs.
# Set alb_internal = true for VPN-only access.
#trivy:ignore:AWS-0053
resource "aws_lb" "this" {
  name                       = substr(local.name, 0, 32)
  internal                   = var.alb_internal
  load_balancer_type         = "application"
  subnets                    = var.alb_internal ? module.vpc.private_subnets : module.vpc.public_subnets
  security_groups            = [aws_security_group.alb.id]
  drop_invalid_header_fields = true
}

resource "aws_lb_target_group" "tg" {
  for_each    = { api = 8000, web = 3000 }
  name        = substr("${local.name}-${each.key}", 0, 32)
  port        = each.value
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = module.vpc.vpc_id
  health_check { path = each.key == "api" ? "/health/ready" : "/login" }
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.this.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.acm_certificate_arn
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.tg["web"].arn
  }
}

resource "aws_lb_listener_rule" "api" {
  listener_arn = aws_lb_listener.https.arn
  priority     = 10
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.tg["api"].arn
  }
  condition {
    path_pattern { values = ["/api/*", "/health/*"] }
  }
}
