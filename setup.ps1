$ErrorActionPreference = 'Stop'

try {
    $venv = Join-Path $PSScriptRoot '.venv'
    $venvPython = Join-Path $venv 'Scripts\python.exe'
    $requirements = Join-Path $PSScriptRoot 'requirements.txt'

    if (-not (Test-Path -LiteralPath $requirements -PathType Leaf)) {
        throw "Cannot find requirements.txt at $requirements."
    }

    if (Test-Path -LiteralPath $venv) {
        if (-not (Test-Path -LiteralPath (Join-Path $venv 'pyvenv.cfg') -PathType Leaf) -or
            -not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
            throw "The existing .venv is not a valid virtual environment. Inspect it before trying again."
        }
        Write-Host 'Using the existing .venv.'
    }
    else {
        $launcher = Get-Command py -ErrorAction SilentlyContinue
        $python = Get-Command python -ErrorAction SilentlyContinue
        if ($launcher) {
            Write-Host 'Creating .venv...'
            & $launcher.Source -3 -m venv $venv
        }
        elseif ($python) {
            Write-Host 'Creating .venv...'
            & $python.Source -m venv $venv
        }
        else {
            throw 'Python 3.10 or later was not found. Install Python for Windows, including Tcl/Tk, and try again.'
        }
        if ($LASTEXITCODE -ne 0) {
            throw 'Failed to create the virtual environment.'
        }
    }

    & $venvPython -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
    if ($LASTEXITCODE -ne 0) {
        throw 'Python 3.10 or later is required. Inspect the .venv and recreate it with a supported Python version.'
    }

    & $venvPython -c "import tkinter; from tkinter import ttk"
    if ($LASTEXITCODE -ne 0) {
        throw 'Tkinter is unavailable. Install or repair Python with Tcl/Tk support, then recreate the virtual environment.'
    }

    Write-Host 'Installing dependencies...'
    & $venvPython -m pip install -r $requirements
    if ($LASTEXITCODE -ne 0) {
        throw 'Dependency installation failed.'
    }

    & $venvPython -c "import pypdf, tkinter"
    if ($LASTEXITCODE -ne 0) {
        throw 'The installed dependencies could not be imported.'
    }

    Write-Host ''
    Write-Host 'Setup complete. Start the GUI with:'
    $gui = Join-Path $PSScriptRoot 'linjebok_gui.py'
    Write-Host "  & '$venvPython' '$gui'"
}
catch {
    [Console]::Error.WriteLine("Setup failed: $($_.Exception.Message)")
    exit 1
}
