output "arn" {
  description = "Identificativo del contenitore, per le politiche di accesso"
  value       = aws_s3_bucket.questo.arn
}
