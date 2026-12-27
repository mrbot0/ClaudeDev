terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.80"
    }
  }
}

resource "aws_s3_bucket" "questo" {
  bucket = var.nome
}

resource "aws_s3_bucket_public_access_block" "questo" {
  bucket                  = aws_s3_bucket.questo.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "questo" {
  bucket = aws_s3_bucket.questo.id

  rule {
    id     = "scadenza"
    status = "Enabled"

    filter {}

    expiration {
      days = var.giorni_di_conservazione
    }
  }
}
