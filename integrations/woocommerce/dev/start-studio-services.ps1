# Dependencias locales de la tienda ya provisionada por WordPress Studio.
$ErrorActionPreference = 'Stop'
$data = Join-Path $env:LOCALAPPDATA 'SentinelPayStudio'
$config = Join-Path $data 'db/my.ini'
if (!(Test-Path -LiteralPath $config)) {
    throw "Esta tienda aún no tiene su base local en $data. Para una instalación nueva usa dev/setup.sh."
}

function Start-LocalDependency($port, $binary, $arguments, $marker) {
    $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener[0].OwningProcess)"
        if (!$owner.CommandLine.Replace('\','/').Contains($marker.Replace('\','/'))) {
            throw "Otro proceso ocupa el puerto $port."
        }
        return
    }
    $proc = Start-Process -FilePath $binary -ArgumentList $arguments -WorkingDirectory $data -WindowStyle Hidden -PassThru
    for ($i = 0; $i -lt 30; $i++) {
        if ($proc.HasExited) { throw "El servicio del puerto $port terminó antes de iniciar." }
        if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
            Where-Object OwningProcess -eq $proc.Id) { return }
        Start-Sleep -Milliseconds 250
    }
    throw "El servicio del puerto $port aún no responde."
}

$mock = Join-Path $PSScriptRoot 'mock.py'
$env:SP_MOCK_DB = Join-Path $data 'mock.sqlite'
Start-LocalDependency 33968 'C:\xampp\mysql\bin\mysqld.exe' @("--defaults-file=`"$config`"", '--bind-address=127.0.0.1') $config
Start-LocalDependency 18968 (Get-Command python.exe).Source @("`"$mock`"") $mock
Write-Output 'MariaDB y el simulador están disponibles. Abre SentinelPay Sandbox en WordPress Studio.'
