output "alb_dns_name" { value = aws_lb.this.dns_name }
output "ecr_repositories" { value = { for k, r in aws_ecr_repository.repo : k => r.repository_url } }
output "db_endpoint" { value = aws_db_instance.pg.address }
output "app_secret_arn" { value = aws_secretsmanager_secret.app.arn }
