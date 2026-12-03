output "bucket_name" {
  value = aws_s3_bucket.raw.id
}

output "extract_function_name" {
  value = aws_lambda_function.extract.function_name
}

output "load_function_name" {
  value = aws_lambda_function.load.function_name
}

output "workgroup_name" {
  value = aws_redshiftserverless_workgroup.main.workgroup_name
}

output "startgg_secret_arn" {
  value = aws_secretsmanager_secret.startgg.arn
}

output "copy_role_arn" {
  value = aws_iam_role.copy.arn
}

output "admin_secret_arn" {
  description = "Secrets Manager secret holding the Redshift admin login (use it to connect in Query Editor v2)."
  value       = aws_redshiftserverless_namespace.main.admin_password_secret_arn
}
