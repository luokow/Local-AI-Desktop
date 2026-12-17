# Run only the repository delivery cases against the configured pack or local source.
[CmdletBinding()]
param(
    [switch]$Source,
    [string]$PythonExe,
    [string]$ValidationScript='D:\codex\scripts\Invoke-GameValidation.ps1'
)
$ErrorActionPreference='Stop'
$deliveryTests=Join-Path $PSScriptRoot 'tools\test_hanhua_delivery.py'
if (!$Source -or !$PythonExe) {
    $workspaceFile=Join-Path $env:LOCALAPPDATA 'Local AI\workspace.txt'
    $workspace=[IO.File]::ReadAllText($workspaceFile).Trim()
    $deliverySettings=Get-Content (Join-Path $workspace 'data\settings.json') -Raw -Encoding utf8 | ConvertFrom-Json
    if (!$PythonExe) { $PythonExe=$deliverySettings.hanhua_python_exe }
}
if ($Source) { $deliveryTools=Join-Path $PSScriptRoot 'tools' }
else { $deliveryTools=Join-Path $deliverySettings.hanhua_pack_root 'tools' }
foreach ($file in @($deliveryTests,$PythonExe,$ValidationScript,(Join-Path $deliveryTools 'review_quality.py'))) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing test prerequisite: $file" }
}
$deliveryCode=@'
import importlib.util, os, sys, tempfile, unittest
from pathlib import Path
suite_file, tools, scratch = [Path(arg).resolve(strict=True) for arg in sys.argv[1:]]
if Path(tempfile.gettempdir()).resolve() != scratch or scratch.drive.lower() != 'd:':
    raise RuntimeError("Unexpected validation temp directory")
def offline(event, args):
    # On Windows asyncio uses a local TCP socket pair for its own wake-up pipe.
    if event == "socket.connect" and args[1][0] in ("127.0.0.1","::1"):
        return
    if event in ("socket.connect", "socket.getaddrinfo", "os.startfile", "subprocess.Popen", "os.system"):
        raise RuntimeError("Unexpected external call from an offline test: " + event)
    if event == "open" and (args[2] or 0)&(os.O_CREAT|os.O_TRUNC|os.O_WRONLY|os.O_RDWR|os.O_APPEND):
        if isinstance(args[0], int) or args[0] == os.devnull:
            return
        if not Path(args[0]).resolve().is_relative_to(scratch):
            raise RuntimeError("Unexpected write outside test directory: " + str(args[0]))
sys.addaudithook(offline)
sys.path.insert(0,str(tools))
spec=importlib.util.spec_from_file_location("delivery_tests",suite_file)
module=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=module
spec.loader.exec_module(module)
suite=unittest.defaultTestLoader.loadTestsFromModule(module)
print("Tests:",suite_file,"\nTools:",tools,flush=True)
result=unittest.TextTestRunner(verbosity=1).run(suite)
for name in ("one_click_rm", "unity_xuat", "review_quality", "image_text_review", "typeset_ocr_local"):
    loaded=Path(sys.modules[name].__file__).resolve()
    if loaded != tools/(name+".py"):
        raise RuntimeError("Wrong module: "+str(loaded))
if not result.testsRun or not result.wasSuccessful() or result.skipped:
    raise SystemExit(1)
'@
& $ValidationScript -Task 'hanhua-delivery-check' -Action {
    param($paths)
    Push-Location -LiteralPath $paths.Runtime
    try {
        & $PythonExe -B -I -X utf8 -c $deliveryCode $deliveryTests $deliveryTools $paths.Temp
        if ($LASTEXITCODE -ne 0) { throw "Hanhua delivery check failed with exit code $LASTEXITCODE" }
    } finally { Pop-Location }
}
