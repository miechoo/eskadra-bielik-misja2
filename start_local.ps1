if (-not (Test-Path ".env")) {
  Copy-Item ".env.local.example" ".env"
  Write-Error "Utworzono .env z .env.local.example. Ustaw własne POSTGRES_PASSWORD i uruchom skrypt ponownie."
  exit 1
}

$postgresPasswordLine = Get-Content ".env" | Where-Object { $_ -match "^POSTGRES_PASSWORD=" } | Select-Object -First 1
if (-not $postgresPasswordLine) {
  Write-Error "Brakuje POSTGRES_PASSWORD w .env."
  exit 1
}

$postgresPassword = $postgresPasswordLine -replace "^POSTGRES_PASSWORD=", ""
if ([string]::IsNullOrWhiteSpace($postgresPassword) -or
    $postgresPassword -match "^CHANGE_ME" -or
    $postgresPassword -match "^rag_example") {
  Write-Error "Zmień POSTGRES_PASSWORD w .env na własną, nieprzykładową wartość przed uruchomieniem stacka."
  exit 1
}

docker compose up --build -d
