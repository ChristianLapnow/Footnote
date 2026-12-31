<#
.SYNOPSIS
    Creates Footnote's Azure resources (first run) and deploys the current code (every run).

.DESCRIPTION
    Everything goes into one resource group, so it can all be deleted together:

      Storage account (static website)              the React app
      Container App (pay per use, scales to zero)   the API, from the image CI publishes
      PostgreSQL Flexible Server (Burstable B1ms)   the database, with pgvector allowed

    Before running it:
      1. Sign in:  az login
      2. Merge to main and wait for the "Publish API image" job in GitHub Actions.
      3. Once only: make the footnote-api package public on GitHub
         (your profile > Packages > footnote-api > Package settings > Change visibility).
      4. Have your OpenAI API key at hand. A first deployment asks for it.

    Running it again is safe. Resources that exist are kept; only the code is updated.
    To delete everything:  az group delete --name footnote-rg

.EXAMPLE
    .\scripts\deploy-azure.ps1 -SecContactEmail you@example.com

.EXAMPLE
    .\scripts\deploy-azure.ps1 -SecContactEmail you@example.com -DatabaseLocation swedencentral

.EXAMPLE
    .\scripts\deploy-azure.ps1 -SecContactEmail you@example.com -EmbeddingProvider fake
#>
param(
    # The contact address sent to the SEC with every request, as the SEC requires.
    [Parameter(Mandatory)]
    [ValidatePattern('^[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$')]
    [string] $SecContactEmail,

    # Azure region, such as 'swedencentral'. Leave out to use the first region
    # your subscription allows (student subscriptions allow only a few).
    [string] $Location = '',

    # Region for the database only, for when Azure will not create one in $Location.
    [string] $DatabaseLocation = '',

    [string] $ResourceGroup = 'footnote-rg',

    # Which published image to run. Default: the newest commit on main.
    [string] $ImageTag = '',

    # Which service makes the embeddings. For 'openai' or 'voyage' you are asked for
    # that provider's API key; 'fake' needs none and stores meaningless vectors.
    # Leave this out to keep the current setting (a first deployment uses 'openai').
    [ValidateSet('', 'openai', 'voyage', 'fake')]
    [string] $EmbeddingProvider = ''
)

$ErrorActionPreference = 'Stop'
# Azure only accepts modern TLS; older Windows PowerShell does not use it by default.
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Write-Step([string] $Message) {
    Write-Host "`n== $Message" -ForegroundColor Cyan
}

function Invoke-Az {
    # Runs an az command and returns what it printed. Stops the script if it fails.
    $output = & az @args
    if ($LASTEXITCODE -ne 0) {
        # Only the first words are repeated here: later arguments can hold secrets.
        throw "This Azure command failed: az $($args[0]) $($args[1]) ... The reason is printed above."
    }
    return $output
}

function Test-AzResource([string[]] $ListCommand, [string] $Name) {
    # True if something with this name is already in the resource group.
    # (The query has no parentheses on purpose: az is a .cmd file on Windows,
    # and cmd.exe misreads an argument that contains them.)
    $found = Invoke-Az @ListCommand --resource-group $ResourceGroup --query "[?name=='$Name'].name" --output tsv
    return "$found".Trim() -eq $Name
}

function Get-AllowedLocations {
    # Student subscriptions carry a policy that allows only a handful of regions,
    # and the list differs from one student to the next. Returns that list, or
    # nothing when the subscription has no such policy.
    $json = & az policy assignment list --disable-scope-strict-match --output json
    if ($LASTEXITCODE -ne 0) { return }
    foreach ($assignment in (ConvertFrom-Json ($json -join "`n"))) {
        if (-not $assignment.parameters) { continue }
        foreach ($parameter in $assignment.parameters.PSObject.Properties) {
            if ($parameter.Name -match 'location' -and $parameter.Value.value -is [array]) {
                return $parameter.Value.value
            }
        }
    }
}

function Get-DatabaseServers {
    # The Footnote database servers in the resource group, each with its name,
    # region and state. Normally none (first run) or one.
    $json = Invoke-Az postgres flexible-server list --resource-group $ResourceGroup --output json
    foreach ($server in (ConvertFrom-Json ($json -join "`n"))) {
        if ($server.name -like 'footnote-db-*') { $server }
    }
}

function Test-ImagePublished([string] $Repository, [string] $Tag) {
    # Asks the GitHub Container Registry for the image without signing in, the
    # same way Azure will. False if it was never published or is still private.
    try {
        $token = (Invoke-RestMethod -Uri "https://ghcr.io/token?scope=repository:${Repository}:pull").token
        $headers = @{
            Authorization = "Bearer $token"
            # The registry answers "not found" unless we name the formats we accept.
            Accept        = 'application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.docker.distribution.manifest.list.v2+json'
        }
        Invoke-WebRequest -Uri "https://ghcr.io/v2/$Repository/manifests/$Tag" -Method Head `
            -Headers $headers -UseBasicParsing | Out-Null
        return $true
    }
    catch {
        return $false
    }
}

function New-Password {
    # 32 random letters and digits. No symbols, so it fits in a database URL as it is.
    $alphabet = 'abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'.ToCharArray()
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $random = -join ($bytes | ForEach-Object { $alphabet[$_ % $alphabet.Length] })
    return "Aa1$random" # the prefix guarantees the mix of character kinds Azure insists on
}

$repoRoot = Split-Path -Parent $PSScriptRoot

Write-Step 'Checking the Azure sign-in'
$subscriptionId = Invoke-Az account show --query id --output tsv

# Two of the names below are shared by everyone on Azure, so the start of the
# subscription id is added to make them unique.
$suffix = "$subscriptionId".Trim().Substring(0, 8)
$webAccount = "footnoteweb$suffix" # storage account names: letters and digits only
$databaseUser = 'footnoteadmin'
$apiName = 'footnote-api'
$environmentName = 'footnote-env'

Write-Step 'Choosing a region'
$allowed = @(Get-AllowedLocations)
if ($allowed.Count -gt 0) {
    Write-Host "This subscription may only use: $($allowed -join ', ')"
    if (-not $Location) { $Location = $allowed[0] }
}
elseif (-not $Location) {
    $Location = 'eastus2'
}
if (-not $DatabaseLocation) { $DatabaseLocation = $Location }
foreach ($region in $Location, $DatabaseLocation) {
    if ($allowed.Count -gt 0 -and $allowed -notcontains $region) {
        throw "This subscription does not allow the region '$region'. Choose one of: $($allowed -join ', ')"
    }
}
Write-Host "Using $Location (database: $DatabaseLocation). To choose another, pass -Location or -DatabaseLocation."

Write-Step 'Checking that the API image is published'
# CI publishes it as ghcr.io/<github owner>/footnote-api:<commit id>.
$remote = git -C $repoRoot remote get-url origin
if ("$remote" -notmatch 'github\.com[:/]([^/]+)/') {
    throw "Could not work out the GitHub owner from the git remote '$remote'."
}
$repository = "$($Matches[1].ToLower())/footnote-api"
if (-not $ImageTag) {
    git -C $repoRoot fetch --quiet origin main
    if ($LASTEXITCODE -ne 0) { throw 'Could not fetch the main branch from GitHub.' }
    $ImageTag = "$(git -C $repoRoot rev-parse origin/main)".Trim()
}
$image = "ghcr.io/${repository}:$ImageTag"
Write-Host $image
if (-not (Test-ImagePublished $repository $ImageTag)) {
    # Found out now rather than after ten minutes of creating Azure resources.
    throw "Azure would not be able to download $image. Either the 'Publish API image' job has not finished for that commit (see the Actions tab on GitHub), or the footnote-api package is still private (make it public under Package settings)."
}

Write-Step 'Checking what is already deployed'
# The group is asked about first: listing what is in a group that does not exist is an error.
$apiExists = $false
if ("$(Invoke-Az group exists --name $ResourceGroup --output tsv)".Trim() -eq 'true') {
    $apiExists = Test-AzResource ('resource', 'list', '--resource-type', 'Microsoft.App/containerApps') $apiName
}
if ($apiExists) {
    Write-Host 'The API is already deployed. This run updates it.'
}
else {
    Write-Host 'This is a first deployment.'
    # The app's own default provider is OpenAI, so a new deployment needs its key.
    if (-not $EmbeddingProvider) { $EmbeddingProvider = 'openai' }
}

# The key is asked for up front, so the script can then run unattended.
$embeddingKey = ''
if ($EmbeddingProvider -and $EmbeddingProvider -ne 'fake') {
    Write-Host "Embeddings will come from $EmbeddingProvider. To deploy without a key, press Ctrl+C and pass -EmbeddingProvider fake."
    $typed = Read-Host "API key for $EmbeddingProvider (your typing is hidden)" -AsSecureString
    $embeddingKey = (New-Object System.Net.NetworkCredential('', $typed)).Password
    if ($embeddingKey -notmatch '^[A-Za-z0-9._-]+$') {
        throw 'That does not look like an API key: expected only letters, digits, dots, dashes and underscores.'
    }
}

Write-Step 'Registering the Azure services the app uses (slow the first time)'
foreach ($namespace in 'Microsoft.App', 'Microsoft.OperationalInsights', 'Microsoft.DBforPostgreSQL', 'Microsoft.Storage') {
    Invoke-Az provider register --namespace $namespace --wait | Out-Null
}

Write-Step "Resource group $ResourceGroup"
Invoke-Az group create --name $ResourceGroup --location $Location --output none

Write-Step 'Storage account (hosts the React app)'
# Created first because the API has to be told the web app's address.
if (-not (Test-AzResource ('storage', 'account', 'list') $webAccount)) {
    # Standard_LRS is the cheapest kind of storage: one copy, in one region.
    Invoke-Az storage account create --name $webAccount --resource-group $ResourceGroup `
        --location $Location --sku Standard_LRS --kind StorageV2 `
        --https-only true --min-tls-version TLS1_2 --allow-blob-public-access false --output none
}
# Turns on "static website": files in the $web container are served as a site.
# The page for an unknown address is also index.html, so that addresses that
# exist only inside the React app, such as /company/AAPL, still load it.
Invoke-Az storage blob service-properties update --account-name $webAccount --auth-mode key `
    --static-website true --index-document index.html --404-document index.html --output none
$webOrigin = "$(Invoke-Az storage account show --name $webAccount --resource-group $ResourceGroup --query primaryEndpoints.web --output tsv)".Trim().TrimEnd('/')

Write-Step 'PostgreSQL (the database)'
$databaseUrl = ''
# The server's name ends with its region. When Azure cannot create a server in
# one region, what is left of that attempt keeps its name for a while, and a
# name can only be used in one region. With the region in the name, a retry
# somewhere else asks for a different name and is not held up.
$servers = @(Get-DatabaseServers)
# A server you stopped to save money still works; one that is being removed does not.
$workingStates = 'Ready', 'Stopped', 'Starting', 'Stopping', 'Updating'
$working = $servers | Where-Object { $workingStates -contains $_.state } | Select-Object -First 1
if ($working) {
    # A server that works is kept, wherever it is: the data is in it.
    $databaseServer = $working.name
    Write-Host "Using the database server that already exists: $databaseServer ($($working.location))."
}
else {
    $databaseServer = "footnote-db-$suffix-$DatabaseLocation"
}
foreach ($server in $servers) {
    if ($server.name -eq $databaseServer) { continue }
    Write-Host "Left over from an earlier attempt, and not used: $($server.name) ($($server.location), $($server.state)). Azure usually removes it by itself. If it stays: az postgres flexible-server delete --resource-group $ResourceGroup --name $($server.name)"
}
if (-not $working -and ($servers | Where-Object { $_.name -eq $databaseServer })) {
    throw "An earlier attempt to create the database in '$DatabaseLocation' is still listed in Azure and is not usable. Wait a few minutes for Azure to remove it, or run the script again with -DatabaseLocation set to another region."
}
if (-not $apiExists) {
    # The password is made up here, given to Azure, and kept only as a secret
    # of the Container App. It is never printed and never written to disk.
    $password = New-Password
    if ($working) {
        # An earlier run stopped part-way. Give the server a password we know.
        Invoke-Az postgres flexible-server update --name $databaseServer --resource-group $ResourceGroup `
            --admin-password $password --output none
    }
    else {
        # B1ms with 32 GB is the smallest size, and the one in Azure's free allowance.
        # "--public-access 0.0.0.0" lets other Azure services connect (the API has
        # no fixed address to allow instead); a password and TLS are still required.
        try {
            Invoke-Az postgres flexible-server create --name $databaseServer --resource-group $ResourceGroup `
                --location $DatabaseLocation --tier Burstable --sku-name Standard_B1ms --storage-size 32 `
                --version 16 --admin-user $databaseUser --admin-password $password `
                --public-access 0.0.0.0 --yes --output none
        }
        catch {
            throw "The database could not be created in '$DatabaseLocation' (the reason is printed above). If it is about the region or capacity, run the script again with -DatabaseLocation set to another region."
        }
    }
    $databaseUrl = "postgresql+psycopg://${databaseUser}:$password@$databaseServer.postgres.database.azure.com:5432/footnote?sslmode=require"
}
# pgvector must be on the server's list of allowed extensions before the app's
# database migration can switch it on.
Invoke-Az postgres flexible-server parameter set --server-name $databaseServer --resource-group $ResourceGroup `
    --name azure.extensions --value VECTOR --output none
if (-not (Test-AzResource ('postgres', 'flexible-server', 'db', 'list', '--server-name', $databaseServer) 'footnote')) {
    Invoke-Az postgres flexible-server db create --server-name $databaseServer --resource-group $ResourceGroup `
        --name footnote --output none
}

Write-Step 'Container App (the API)'
if (-not (Test-AzResource ('containerapp', 'env', 'list') $environmentName)) {
    # "--logs-destination none" avoids a Log Analytics workspace, which is billed.
    # Live logs still work:  az containerapp logs show --name footnote-api ...
    Invoke-Az containerapp env create --name $environmentName --resource-group $ResourceGroup `
        --location $Location --logs-destination none --output none
}
$settings = @(
    "SEC_CONTACT_EMAIL=$SecContactEmail",
    "CORS_ORIGINS=$webOrigin", # only the web app may call the API from a browser
    # Azure stands between visitors and the API and passes on their address.
    # Accounts stay off all the same: ACCOUNTS_ENABLED is not set, because public
    # sign-up should be a decision of its own, and it needs a secret IP_HASH_KEY too.
    "BEHIND_PROXY=true"
)
if ($EmbeddingProvider) { $settings += "EMBEDDING_PROVIDER=$EmbeddingProvider" }
# The key is stored as a secret named after its provider (openai-api-key) and
# reaches the app under the name that provider's own tools use (OPENAI_API_KEY).
$keySecret = "${EmbeddingProvider}-api-key"
if ($embeddingKey) { $settings += "$($EmbeddingProvider.ToUpper())_API_KEY=secretref:$keySecret" }

if ($apiExists) {
    if ($embeddingKey) {
        Invoke-Az containerapp secret set --name $apiName --resource-group $ResourceGroup `
            --secrets "$keySecret=$embeddingKey" --output none
    }
    Invoke-Az containerapp update --name $apiName --resource-group $ResourceGroup `
        --image $image --set-env-vars @settings --output none
}
else {
    # Secrets are stored by Azure and handed to the app as environment variables.
    $secrets = @("database-url=$databaseUrl")
    if ($embeddingKey) { $secrets += "$keySecret=$embeddingKey" }
    # One small replica at most, and none at all while nobody is using the app.
    Invoke-Az containerapp create --name $apiName --resource-group $ResourceGroup `
        --environment $environmentName --image $image --target-port 8000 --ingress external `
        --cpu 0.5 --memory 1.0Gi --min-replicas 0 --max-replicas 1 `
        --secrets @secrets `
        --env-vars 'DATABASE_URL=secretref:database-url' @settings --output none
}
$apiHost = "$(Invoke-Az containerapp show --name $apiName --resource-group $ResourceGroup --query properties.configuration.ingress.fqdn --output tsv)".Trim()

Write-Step "Waiting for the API to answer at https://$apiHost/health"
$healthy = $false
foreach ($attempt in 1..30) {
    try {
        $health = Invoke-RestMethod -Uri "https://$apiHost/health" -TimeoutSec 20
        if ($health.status -eq 'ok') {
            $healthy = $true
            break
        }
    }
    catch {
        # Not up yet: the container is still starting or running migrations.
    }
    Start-Sleep -Seconds 10
}
if (-not $healthy) {
    throw "The API did not come up. Read its log with: az containerapp logs show --name $apiName --resource-group $ResourceGroup --tail 50"
}

Write-Step 'Building and uploading the web app'
Push-Location (Join-Path $repoRoot 'frontend')
try {
    # Vite writes this address into the JavaScript when it builds.
    $env:VITE_API_URL = "https://$apiHost"
    npm ci
    if ($LASTEXITCODE -ne 0) { throw 'npm ci failed.' }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw 'The web app did not build.' }
}
finally {
    Remove-Item Env:VITE_API_URL -ErrorAction SilentlyContinue
    Pop-Location
}
# "no-cache" makes browsers check for a newer copy on every visit (a quick
# check, not a re-download), so a new deployment shows up straight away.
Invoke-Az storage blob upload-batch --account-name $webAccount --auth-mode key `
    --destination '$web' --source (Join-Path $repoRoot 'frontend\dist') `
    --overwrite --content-cache-control no-cache --no-progress --output none

Write-Host "`nDeployed." -ForegroundColor Green
Write-Host "  Web app: $webOrigin"
Write-Host "  API:     https://$apiHost"
Write-Host "`nTo preload the demo companies, so that visitors find filings ready to read:"
Write-Host "  docker compose exec api python -m app.seed --api-url https://$apiHost"
Write-Host "`nThe database is the only part billed while idle. To pause it between demos:"
Write-Host "  az postgres flexible-server stop --resource-group $ResourceGroup --name $databaseServer"
