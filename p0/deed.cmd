@echo off
rem deed launcher: ? cargo ?? PATH ?????? DEED_CARGO_BIN / CARGO_HOME / ??? cargo
if defined DEED_CARGO_BIN set "PATH=%DEED_CARGO_BIN%;%PATH%"
if defined CARGO_HOME if exist "%CARGO_HOME%\bin\cargo.exe" set "PATH=%CARGO_HOME%\bin;%PATH%"
if exist "%USERPROFILE%\.cargo\bin\cargo.exe" set "PATH=%USERPROFILE%\.cargo\bin;%PATH%"
"%~dp0target\debug\deed.exe" %*
