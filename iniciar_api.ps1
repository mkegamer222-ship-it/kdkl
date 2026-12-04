[CmdletBinding()]
param(
    [string]$Endereco = "127.0.0.1",
    [int]$Porta = 8787,
    [switch]$Sincronizar,
    [switch]$Abrir,
    [switch]$SemInstalar
)

$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $raiz

$venv = Join-Path $raiz ".venv"
$python = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    $base = Get-Command python -ErrorAction SilentlyContinue
    if (-not $base) {
        throw "Python nao encontrado no PATH. Instale Python 3.11+ e tente novamente."
    }
    Write-Host "Criando ambiente virtual em .venv ..."
    & $base.Source -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Falha ao criar a .venv." }
}

if (-not $SemInstalar) {
    Write-Host "Instalando dependencias ..."
    & $python -m pip install --disable-pip-version-check --quiet -r (Join-Path $raiz "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar as dependencias." }
}

$argumentos = @("-m", "kdkl_api", "servir", "--host", $Endereco, "--porta", "$Porta")
if ($Sincronizar) { $argumentos += "--sincronizar" }
if ($Abrir) { $argumentos += "--abrir" }

Write-Host "Iniciando KDKL API em http://$Endereco`:$Porta"
& $python @argumentos
exit $LASTEXITCODE