# Requires prepared artifacts. See 方案.md. Runs only synthetic local fixtures.
param([Parameter(Mandatory=$true)][string]$WorkDir, [switch]$Compare)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $WorkDir).Path
$tools = Join-Path $root 'bin'
$war = Join-Path $root 'oops/target/oops-0.3.0-SNAPSHOT.war'
$java = 'maven@sha256:1a352420f7aba21f5ad08df31bab55f74c013fb491f1ae8ab1dd7ff9ed698584'
$tomcat = 'tomcat@sha256:538e88139af3957d8ab5ef1cdf721e2dbbfd8d5175696d8344602ccb64bee1e1'
$hashes = @{
    'themis.jar'='E5E517B21B7FE94373B17C3A191652B1CF9B8641E575E3AA65808ECF3A112D6D'
    'HermiT.jar'='97E53F519720A0A2E328556E03B806AA239347C85E57637A935E6433ED2AD3A8'
}
foreach ($name in $hashes.Keys) {
    if ((Get-FileHash -LiteralPath (Join-Path $tools $name)).Hash -ne $hashes[$name]) {throw "Unexpected JAR: $name"}
}
if (!(Test-Path -LiteralPath $war -PathType Leaf)) {throw "Missing $war"}
$run = Join-Path $root ('run-' + [guid]::NewGuid().ToString('N'))
$cases = Join-Path $run 'cases'
$out = Join-Path $run 'restricted'
New-Item -ItemType Directory -Path $cases,$out | Out-Null
Write-Output "Run directory: $run"
python -X utf8 "$PSScriptRoot/test_draft.py" --cases $cases
if ($LASTEXITCODE) {throw 'RDF checks failed'}
Copy-Item -LiteralPath "$PSScriptRoot/ProbeOops.java" -Destination $cases
$limits = @('--rm','--pull=never','--network','none','--cap-drop','ALL','--security-opt','no-new-privileges',
            '--cpus','2','--memory','1700m','-v',"${cases}:/cases:ro")
$isolated = @('--read-only','--tmpfs','/tmp:rw,size=128m','-v',"${tools}:/tools:ro",'-w','/tmp','--entrypoint','bash')
docker run @limits @isolated $java -ec 'javac -encoding UTF-8 -cp /tools/HermiT.jar -d . /cases/CheckOntology.java && timeout 80 java -cp .:/tools/HermiT.jar CheckOntology $(cat /cases/expected.txt)'
if ($LASTEXITCODE) {throw 'OWL checks failed'}
foreach ($case in 'yes','no') {
    $result = docker run @limits @isolated $java -c "timeout 30 java -jar /tools/themis.jar -t /cases/$case.txt -f list -o /cases/demo.owl -r json 2>&1"
    $code = $LASTEXITCODE
    $result | Set-Content -Encoding utf8 -LiteralPath "$run/themis-$case.txt"
    if ($code -ne 0 -or ($result -join ' ') -notmatch 'UnknownHostException: themis.linkeddata.es') {
        throw "Themis behavior changed, review $case"
    }
    Write-Warning "Themis $case unavailable offline (exit $code). Do not enable."
}
function Invoke-OopsProbe([string]$Target, [string]$Mode) {
    docker run @limits -v "${war}:/usr/local/tomcat/webapps/ROOT.war:ro" -v "${Target}:/out" $tomcat bash -c "catalina.sh run >/out/tomcat.log 2>&1 & timeout 150 java /cases/ProbeOops.java $Mode"
    if ($LASTEXITCODE) {throw 'OOPS probe failed'}
}
Invoke-OopsProbe $out ''
python -X utf8 "$PSScriptRoot/check_oops.py" $out
if ($LASTEXITCODE) {throw 'P11 verification failed'}
if ($Compare) {
    $compareDir = Join-Path $run 'compare'
    New-Item -ItemType Directory -Path $compareDir | Out-Null
    Invoke-OopsProbe $compareDir 'compare'
    if (!(Select-String -Quiet -LiteralPath "$compareDir/tomcat.log" -SimpleMatch 'UnknownHostException: www.licensius.appspot.com')) {
        throw 'P41 behavior changed, inspect results'
    }
    $legacy = Get-Content "$compareDir/legacy.txt" -Raw | ConvertFrom-Json
    if ($null -eq $legacy.stackTrace) {throw 'Inspect legacy response'}
    Write-Warning 'P41 external lookup blocked. Legacy request returned an error body.'
}

