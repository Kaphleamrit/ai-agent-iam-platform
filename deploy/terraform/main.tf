terraform {
  required_version = ">= 1.8, < 2.0"
  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "2.37.1"
    }
  }
}

variable "kubeconfig" {
  type    = string
  default = "~/.kube/config"
}

variable "context" {
  description = "Select an existing LOCAL Kubernetes context. No cloud resources are created."
  type        = string
}

provider "kubernetes" {
  config_path    = pathexpand(var.kubeconfig)
  config_context = var.context
}

resource "kubernetes_manifest" "namespace" {
  manifest = jsondecode(file("${path.module}/../kubernetes/namespace.json"))
}

locals {
  resources = jsondecode(file("${path.module}/../generated/kubernetes.json")).items
}

resource "kubernetes_manifest" "stack" {
  for_each   = { for resource in local.resources : "${resource.kind}/${resource.metadata.name}" => resource }
  manifest   = each.value
  depends_on = [kubernetes_manifest.namespace]
}

output "namespace" {
  value = kubernetes_manifest.namespace.manifest.metadata.name
}
