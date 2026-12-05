#!/usr/bin/env bash
# Deploy to Azure Container Apps. Requires: az login. Fill in names/secrets below. NOT yet executed.
set -euo pipefail
RG=${RG:-rg-hcrag}; LOC=${LOC:-eastus}; ENV=${ENV:-hcrag-env}; APP=${APP:-hcrag-api}
ACR=${ACR:?set ACR to a globally unique registry name}
az group create -n $RG -l $LOC
az acr create -g $RG -n $ACR --sku Basic --admin-enabled true
az acr build -r $ACR -t hcrag:latest .
az containerapp env create -g $RG -n $ENV -l $LOC
az containerapp create -g $RG -n $APP --environment $ENV --image $ACR.azurecr.io/hcrag:latest \
  --registry-server $ACR.azurecr.io --target-port 8000 --ingress external \
  --min-replicas 2 --max-replicas 10 --scale-rule-name http --scale-rule-type http --scale-rule-http-concurrency 50 \
  --env-vars HCRAG_REDIS_URL=secretref:redis-url HCRAG_TRACE_FILE=0
az containerapp show -g $RG -n $APP --query properties.configuration.ingress.fqdn -o tsv
