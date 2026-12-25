@echo off
setlocal
set "ROOT=%~dp0"
set "EXE=%ROOT%app\NecroClawDesktop\bin\Release\net9.0-windows\NecroClaw.exe"
set "PROJ=%ROOT%app\NecroClawDesktop\NecroClawDesktop.csproj"

if not exist "%EXE%" (
    echo [NecroClaw] Building native Windows desktop app ^(Release^)...
    dotnet build "%PROJ%" -c Release
    if errorlevel 1 (
        echo [NecroClaw] Build failed. Ensure .NET 9 SDK is installed.
        pause
        exit /b 1
    )
)

start "" "%EXE%" %*
endlocal
