param([string]$DeployerPath, [string]$WorkDirectory, [string]$TracePath, [switch]$HeadlessScenario, [switch]$ExpiredHeadlessScenario)
$ErrorActionPreference = 'Stop'
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($DeployerPath, [ref]$null, [ref]$errors)
if ($errors) { throw 'deployer has parse errors' }
$want = @('Quote-Arg', 'Start-Ssh', 'Wait-Probe', 'Test-ProbeStalled', 'Get-ProbeStalledMsg',
  'Get-LoginAsUser', 'Test-Connected', 'Finish', 'Get-Result', 'Get-ShowLines', 'Parse-Target', 'Assert-Target')
foreach ($fn in $ast.FindAll({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true)) {
  if ($want -contains $fn.Name) { . ([scriptblock]::Create($fn.Extent.Text)) }
}
$realStart = (Get-Command Start-Ssh).ScriptBlock
$realFinish = (Get-Command Finish).ScriptBlock
$source = [IO.File]::ReadAllText($DeployerPath)
$tickAst = $ast.Find({ param($node)
  $node -is [System.Management.Automation.Language.InvokeMemberExpressionAst] -and
  $node.Expression.Extent.Text -eq '$timer' -and $node.Member.Value -eq 'Add_Tick'
}, $true)
$tick = $tickAst.Arguments[0].ScriptBlock.GetScriptBlock()
$clickAst = $ast.Find({ param($node)
  $node -is [System.Management.Automation.Language.InvokeMemberExpressionAst] -and
  $node.Expression.Extent.Text -eq '$btn' -and $node.Member.Value -eq 'Add_Click'
}, $true)
$click = $clickAst.Arguments[0].ScriptBlock.GetScriptBlock()

function New-FakeJob([bool]$exited = $false, [long]$elapsed = 0, [bool]$waitResult = $true) {
  $process = [pscustomobject]@{ HasExited = $exited; ExitCode = 255; Handle = 1; Killed = 0; Waited = $null; WaitResult = $waitResult }
  $process | Add-Member ScriptMethod WaitForExit {
    param($milliseconds)
    $this.Waited = $milliseconds
    if ($script:TracePath) {
      $line = if ($null -eq $milliseconds) { 'UNBOUNDED' } else { [string]$milliseconds }
      [IO.File]::AppendAllText($script:TracePath, $line + "`n")
    }
    return $this.WaitResult
  }
  $process | Add-Member ScriptMethod Kill { $this.Killed++ }
  return @{ Proc = $process; Watch = [pscustomobject]@{ ElapsedMilliseconds = $elapsed }; Text = ''; Pending = ''; Started = [DateTime]::UtcNow }
}
function Read-New($job) { return $job.TextToRead }
function Say($text) {}
function Remove-Secrets { $script:removed++ }
function New-Payload { return '' }
function Explain($text) { return 'synthetic probe failure' }
function Check-Prereqs {}
function Copy-Key($key) { return 'REDACTED' }
function Get-SshArgs($key, $password) { return @('REDACTED') }
$Work = $WorkDirectory
$SshExe = 'REDACTED'
$ProbeCmd = { 'synthetic probe' }
$InstallCmd = { 'synthetic install' }
$script:starts = 0
$script:removed = 0
function Start-Ssh($sshArgs, $remote, $stdinFile) {
  $script:starts++
  if ($script:startFails) { throw 'synthetic SSH startup failure' }
  $job = New-FakeJob (-not $script:runningStart) $(if ($script:starts -eq 1) { 1234 } else { 9999 })
  $script:lastStartedJob = $job
  if ($ExpiredHeadlessScenario) {
    $job.Watch.ElapsedMilliseconds = 60000
    if ($script:starts -gt 1) { [IO.File]::AppendAllText($script:TracePath, "UNEXPECTED_START`n") }
  }
  if ($HeadlessScenario) {
    if ($script:starts -eq 1) { $job.TextToRead = 'Please login as the user "ubuntu" rather than the user "root".' }
    elseif ($script:starts -eq 2) { $job.Proc.ExitCode = 0; $job.TextToRead = "connected`n" }
    else {
      $job.Proc.ExitCode = 0
      $job.TextToRead = 'V2V_RESULT:' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('{"auto":{"name":"fixture"}}'))
    }
  }
  return $job
}
function Complete-Deploy($result, $main, $noImport) {
  if ($HeadlessScenario -and -not $noImport) { throw 'headless must not import into a real client' }
  $script:savedOwner = @($script:Server, $script:Port, $script:main)
  if ($script:completeFails) { throw 'synthetic save failure' }
  return @{ File = 'REDACTED'; Rec = @{ admin_password = 'REDACTED'; sub_url = ''; name = 'fixture'; ai = @{ summary = '' } }; Client = $null; Imported = $false; Join = ''; JoinMsg = ''; Ports = @() }
}
function Show-Result($state) {
  $script:shown++
  $script:shownWhileEnabled = $btn.Enabled
}
if ($HeadlessScenario) {
  $Headless = $true; $Server = 'example.com'; $User = 'root'; $Port = 22; $Main = ''; $Key = ''; $Pass = ''
  $InstallDeadline = 1800; $completeFails = $false
  $start = $source.IndexOf('if ($Headless) {')
  $end = $source.IndexOf('# ---------------------------------------------------------------- window', $start)
  & ([scriptblock]::Create($source.Substring($start, $end - $start)))
  throw 'headless branch did not return its exit status'
}

Add-Type -TypeDefinition @'
namespace Windows.Forms {
  public static class Application {
    public static System.Action Callback;
    public static void DoEvents() { if (Callback != null) Callback(); }
  }
  public static class MessageBox {
    public static int Show(string text) { return 0; }
    public static int Show(string text, string title) { return 0; }
  }
}
'@
if ([Windows.Forms.Application].FullName -ne 'Windows.Forms.Application') { throw 'the test must use the fake UI type' }
$script:passed = 0; $script:failed = 0
function Assert($condition, [string]$message) { if (-not $condition) { throw $message } }
function Case([string]$name, [scriptblock]$body) {
  try { & $body; $script:passed++; Write-Output "PASS $name" }
  catch { $script:failed++; Write-Output "FAIL $name [$($_.Exception.GetType().Name)]" }
}
function Reset-Ui {
  $script:btn = [pscustomobject]@{ Enabled = $false; Text = 'working' }
  $script:status = [pscustomobject]@{ Text = '' }
  $script:timer = [pscustomobject]@{ Stopped = 0; Started = 0; StartFails = $false }
  $script:timer | Add-Member ScriptMethod Stop { $this.Stopped++ }
  $script:timer | Add-Member ScriptMethod Start { $this.Started++; if ($this.StartFails) { throw 'synthetic timer startup failure' } }
  $script:Server = 'example.com'; $script:Port = 22; $script:main = ''; $script:User = 'root'
  $script:probeRetried = $false; $script:stage = 'probe'; $script:sshArgs = @('REDACTED', 'root@example.com')
  $script:tbUser = [pscustomobject]@{ Text = 'root' }
  $script:tbHost = [pscustomobject]@{ Text = 'example.com' }
  $script:tbPort = [pscustomobject]@{ Text = '22' }
  $script:tbPw = [pscustomobject]@{ Text = '' }
  $script:keyFile = 'REDACTED'; $script:mainHosts = @('')
  $script:cbMain = [pscustomobject]@{ SelectedIndex = 0 }
  $script:log = [pscustomobject]@{ Cleared = 0 }
  $script:log | Add-Member ScriptMethod Clear { $this.Cleared++ }
  $script:job = New-FakeJob
  $script:job.Text = 'V2V_RESULT:' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('{"auto":{}}'))
  $script:job.TextToRead = ''
  $script:shown = 0; $script:shownWhileEnabled = $null; $script:removed = 0; $script:starts = 0; $script:completeFails = $false
  $script:startFails = $false; $script:runningStart = $false; $script:lastStartedJob = $null
  $script:savedOwner = $null; $script:finishCalls = 0; $script:finishOk = $null
  [Windows.Forms.Application]::Callback = $null
}
function Finish($ok, $message) { $script:finishCalls++; $script:finishOk = $ok }

Case 'headless wait receives the remaining shared budget' {
  $j = New-FakeJob $true 1234 $true
  Wait-Probe $j
  Assert ($j.Proc.Waited -eq 58766) 'remaining milliseconds were not passed'
  Assert ($j.Proc.Killed -eq 0) 'completed probe was killed'
}
Case 'headless wait timeout requests process termination and fails' {
  $j = New-FakeJob $false 59000 $false
  $threw = $false; try { Wait-Probe $j } catch { $threw = $true }
  Assert ($threw -and $j.Proc.Killed -eq 1 -and $j.Proc.Waited -eq 1000) 'timeout was not bounded'
}
Case 'expired probe budget does not start another full wait' {
  $j = New-FakeJob $false 70000 $false
  try { Wait-Probe $j } catch {}
  Assert ($j.Proc.Waited -eq 0 -and $j.Proc.Killed -eq 1) 'expired budget was reset'
}
Case 'GUI timer stops a hanging probe before any installer starts' {
  Reset-Ui
  $script:job = New-FakeJob $false 60000 $false; $script:job.TextToRead = ''
  & $tick
  Assert ($script:job.Proc.Killed -eq 1 -and $script:finishCalls -eq 1 -and $script:finishOk -eq $false) 'GUI probe was not stopped'
  Assert ($script:starts -eq 0) 'installer started after timeout'
}
Case 'GUI cloud username correction retains the original clock' {
  Reset-Ui
  $script:job.Proc.HasExited = $true
  $script:job.Text = 'Please login as the user "ubuntu" rather than the user "root".'
  $watch = $script:job.Watch; $watch.ElapsedMilliseconds = 59000
  & $tick
  Assert ([object]::ReferenceEquals($script:job.Watch, $watch)) 'retry reset the deadline'
  Assert ($script:starts -eq 1 -and $script:probeRetried) 'one correction was not recorded'
}
Case 'GUI performs at most one username correction' {
  Reset-Ui
  $script:probeRetried = $true; $script:job.Proc.HasExited = $true
  $script:job.Text = 'Please login as the user "ubuntu" rather than the user "root".'
  & $tick
  Assert ($script:starts -eq 0 -and $script:finishCalls -eq 1 -and $script:finishOk -eq $false) 'second correction was allowed'
}
Case 'an expired completed probe cannot launch a username retry' {
  Reset-Ui
  $script:job.Proc.HasExited = $true; $script:job.Watch.ElapsedMilliseconds = 60000
  $script:job.Text = 'Please login as the user "ubuntu" rather than the user "root".'
  & $tick
  Assert ($script:starts -eq 0 -and $script:finishCalls -eq 1 -and $script:finishOk -eq $false) 'expired phase restarted'
}
Case 'successful GUI probe advances to the existing install stage' {
  Reset-Ui
  $script:job.Proc.HasExited = $true; $script:job.Proc.ExitCode = 0; $script:job.Text = "connected`n"
  & $tick
  Assert ($script:stage -eq 'install' -and $script:starts -eq 1) 'successful probe did not advance'
}
Case 'Start-Ssh owns a monotonic clock without starting a real process' {
  function Start-Process { param($FilePath, $ArgumentList, $RedirectStandardInput, $RedirectStandardOutput, $RedirectStandardError, $WindowStyle, [switch]$PassThru) return (New-FakeJob).Proc }
  $j = & $realStart @('REDACTED') 'synthetic command' ''
  Assert ($j.Watch -is [Diagnostics.Stopwatch]) 'clock is missing or wall-clock based'
}
Case 'completion keeps the current owner while DoEvents pumps callbacks' {
  Reset-Ui
  [Windows.Forms.Application]::Callback = {
    if ($script:btn.Enabled) { $script:Server = '198.51.100.1'; $script:Port = 2222; $script:main = '198.51.100.2' }
  }
  & $realFinish $true ''
  Assert ($script:savedOwner[0] -eq 'example.com' -and $script:savedOwner[1] -eq 22 -and $script:savedOwner[2] -eq '') 'another click changed the record owner'
  Assert ($script:btn.Enabled -and $script:shown -eq 1 -and $script:removed -eq 1 -and $script:shownWhileEnabled -eq $false) 'completion did not release busy state'
}
Case 'completion failure still releases the button' {
  Reset-Ui; $script:completeFails = $true
  & $realFinish $true ''
  Assert ($script:btn.Enabled -and $script:shown -eq 0 -and $script:removed -eq 1) 'failed completion left a stuck UI'
}
Case 'failed deployment clears secrets and permits another attempt' {
  Reset-Ui
  & $realFinish $false 'synthetic failure'
  Assert ($script:btn.Enabled -and $script:removed -eq 1 -and $script:shown -eq 0) 'failed deployment did not release busy state'
}
Case 'actual click handler restores retry state after SSH startup fails' {
  Reset-Ui; $script:job = $null; $script:btn.Enabled = $true; $script:startFails = $true
  & $click
  Assert ($script:btn.Enabled -and $script:btn.Text -eq '一键部署') 'SSH startup failure left a stuck button'
  Assert ($script:timer.Stopped -eq 1 -and $script:timer.Started -eq 0 -and $script:removed -eq 1) 'startup failure did not stop and clean up'
  Assert ($null -eq $script:job -and $script:stage -eq '' -and $script:status.Text -eq '') 'failed startup retained active state'
}
Case 'actual click handler can retry after a failed start' {
  Reset-Ui; $script:job = $null; $script:btn.Enabled = $true; $script:startFails = $true
  & $click
  Assert $script:btn.Enabled 'retry could not be clicked'
  $script:startFails = $false
  & $click
  Assert ($script:starts -eq 2 -and $script:timer.Started -eq 1 -and -not $script:btn.Enabled) 'retry did not start a new busy attempt'
  Assert ($script:stage -eq 'probe' -and $null -ne $script:job) 'retry did not own a new probe'
}
Case 'timer startup failure requests cleanup of the newly started process' {
  Reset-Ui; $script:job = $null; $script:btn.Enabled = $true; $script:runningStart = $true; $script:timer.StartFails = $true
  & $click
  Assert ($script:lastStartedJob.Proc.Killed -eq 1 -and $null -eq $script:job) 'partially started process retained its job'
  Assert ($script:btn.Enabled -and $script:timer.Stopped -eq 1 -and $script:removed -eq 1) 'partial start did not release resources'
}
Case 'unexpected receipt decoding failure still clears secrets and busy state' {
  Reset-Ui
  function Get-Result($text) { throw 'synthetic result decoder failure' }
  $threw = $false; try { & $realFinish $true '' } catch { $threw = $true }
  Assert ($threw -and $script:removed -eq 1 -and $script:job.Text -eq '') 'decode failure retained secrets'
  Assert ($script:btn.Enabled -and $script:shown -eq 0) 'decode failure did not release busy state'
}
Write-Output "$script:passed passed; $script:failed failed"
if ($script:failed) { exit 1 }
