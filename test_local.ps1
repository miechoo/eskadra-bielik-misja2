$ErrorActionPreference = "Stop"

Write-Host "Ingest przykładowego CSV..."
curl.exe -X POST "http://localhost:8080/ingest" -F "file=@vector_store/hotel_rules.csv"

Write-Host ""
Write-Host "Test zapytania RAG..."
curl.exe -X POST "http://localhost:8080/ask" -H "Content-Type: application/json" -d '{"query":"Jak często powinien być mierzony poziom chloru w basenie?"}'

Write-Host ""
Write-Host "Test baseline bez RAG..."
curl.exe -X POST "http://localhost:8080/ask_direct" -H "Content-Type: application/json" -d '{"query":"Jak często powinien być mierzony poziom chloru w basenie?"}'
