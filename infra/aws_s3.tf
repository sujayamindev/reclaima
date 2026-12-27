import {
  to = aws_s3_bucket.receipts
  id = var.s3_bucket_name
}

resource "aws_s3_bucket" "receipts" {
  bucket = var.s3_bucket_name

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_public_access_block" "receipts" {
  bucket = aws_s3_bucket.receipts.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Versioning protects against files being deleted or overwritten by mistake. The
# lifecycle rules below make sure that deleted files don't stay forever.
import {
  to = aws_s3_bucket_versioning.receipts
  id = var.s3_bucket_name
}

resource "aws_s3_bucket_versioning" "receipts" {
  bucket = aws_s3_bucket.receipts.id

  versioning_configuration {
    status = "Enabled"
  }
}

import {
  to = aws_s3_bucket_lifecycle_configuration.receipts
  id = var.s3_bucket_name
}

# The bucket has one lifecycle configuration, so every rule must be listed here.
resource "aws_s3_bucket_lifecycle_configuration" "receipts" {
  bucket = aws_s3_bucket.receipts.id

  # The privacy policy promises this limit: https://reclaima.sujaya.dev/privacy/
  rule {
    id     = "remove-deleted-files"
    status = "Enabled"
    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    expiration {
      expired_object_delete_marker = true
    }
  }

  # Written daily by backend/app/services/backup_service.py.
  rule {
    id     = "expire-database-backups"
    status = "Enabled"

    filter {
      prefix = "backups/"
    }

    expiration {
      days = 30
    }

    noncurrent_version_expiration {
      noncurrent_days = 1
    }
  }

  rule {
    id     = "cleanup-temp-folder"
    status = "Enabled"

    filter {
      prefix = "temp/"
    }

    expiration {
      days = 7
    }

    noncurrent_version_expiration {
      noncurrent_days = 7
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  # Defect photos are only needed to make the claim PDF, which includes them.
  rule {
    id     = "expire-defect-images"
    status = "Enabled"

    filter {
      tag {
        key   = "Type"
        value = "DefectImage"
      }
    }

    expiration {
      days = 7
    }
  }

  depends_on = [aws_s3_bucket_versioning.receipts]
}
