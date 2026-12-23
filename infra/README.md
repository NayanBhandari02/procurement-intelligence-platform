# Host it on Azure

GitHub Actions tests every change, builds the image and, once you switch it on, deploys it to Azure Container Apps. The apps stop when idle. The registry and logs still cost a little each month, so check current prices first.

The templates have not been deployed yet. Expect to fix small things the first time.

## One-time setup

You need an Azure subscription with the Owner role, the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), and the [GitHub CLI](https://cli.github.com) signed in to the account that owns the repository. Change the first three lines.

```bash
GROUP=procurement-demo
REGISTRY=<a unique name, letters and numbers only>
REPO=<your GitHub name>/procurement-intelligence-platform

az login
for provider in Microsoft.App Microsoft.ContainerRegistry Microsoft.OperationalInsights Microsoft.ManagedIdentity; do
  az provider register --namespace $provider --wait
done
az group create --name $GROUP --location southcentralus
az deployment group create --resource-group $GROUP --template-file infra/foundation.bicep --parameters registryName=$REGISTRY

# Let GitHub deploy from the main branch, without a stored password.
# GitHub decides how it names the repository to Azure, so ask it. Newer repositories include ID numbers.
SUBJECT=$(gh api repos/$REPO/actions/oidc/customization/sub --jq ".sub_claim_prefix // \"repo:$REPO\"")
CLIENT_ID=$(az ad app create --display-name procurement-github --query appId --output tsv)
az ad sp create --id $CLIENT_ID
az ad app federated-credential create --id $CLIENT_ID --parameters "{\"name\":\"main\",\"issuer\":\"https://token.actions.githubusercontent.com\",\"subject\":\"$SUBJECT:ref:refs/heads/main\",\"audiences\":[\"api://AzureADTokenExchange\"]}"
az role assignment create --assignee $CLIENT_ID --role Contributor --scope $(az group show --name $GROUP --query id --output tsv)

echo "Client: $CLIENT_ID"
az account show --query "{tenant:tenantId, subscription:id}"
```

In GitHub, open Settings, Secrets and variables, Actions, Variables. Add:

| Variable | Value |
|---|---|
| `AZURE_CLIENT_ID` | Client value printed above |
| `AZURE_TENANT_ID` | Tenant printed above |
| `AZURE_SUBSCRIPTION_ID` | Subscription printed above |
| `AZURE_RESOURCE_GROUP` | Your `GROUP` |
| `AZURE_REGISTRY` | Your `REGISTRY` |
| `AZURE_DEPLOY` | `true` |

Run the `ci-cd` workflow. The dashboard address appears in its summary.

## Use a language model on Azure (optional)

Without this, the Ask tab runs in the free offline mode. In the same GitHub settings, add:

| Kind | Name | Value |
|---|---|---|
| Secret | `ANTHROPIC_API_KEY` | Your key. Use the Secrets tab, not Variables |
| Variable | `AGENT_MODEL` | `anthropic:claude-sonnet-5-6` |
| Variable | `AGENT_DAILY_LIMIT` | Optional, 100 if not set |

Run the workflow again. The key is stored as a Container Apps secret.

**The dashboard is public, so anyone with the address can spend your credit.** The daily limit starts again when the app restarts, which happens whenever it has been idle. Treat it as a brake, and set a monthly spend limit in the Claude Console as the real cap. To turn the model off, delete the `AGENT_MODEL` variable and run the workflow again.

## Turn it off

Set `AZURE_DEPLOY` to `false`, then delete everything:

```bash
az group delete --name $GROUP
az ad app delete --id $CLIENT_ID
```

## What this does not do

The warehouse is still DuckDB, built into the image. New data ships as a commit to `data/incoming`. Agent approvals and logs are lost when the app stops, so a real deployment needs a database for them. Moving the dbt models to Azure Databricks is the next step. It needs some SQL changes and a workspace to test in.
