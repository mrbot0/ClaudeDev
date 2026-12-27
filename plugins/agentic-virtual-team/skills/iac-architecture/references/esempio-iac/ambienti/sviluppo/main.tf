terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }

  backend "s3" {
    bucket       = "acme-stato-sviluppo"
    key          = "ordini/terraform.tfstate"
    region       = "eu-south-1"
    encrypt      = true
    use_lockfile = true
  }
}

locals {
  etichette = {
    app           = "ordini"
    environment   = "sviluppo"
    owner         = "gruppo-ordini"
    "cost-center" = "cc-1200"
    "managed-by"  = "terraform"
  }
}

provider "aws" {
  region = "eu-south-1"

  default_tags {
    tags = local.etichette
  }
}

module "esportazioni" {
  source = "../../moduli/archivio"

  nome                    = "acme-ordini-esportazioni-sviluppo"
  giorni_di_conservazione = 30
}
