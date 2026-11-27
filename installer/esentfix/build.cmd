@echo off
rem Builds Torii's esent.dll (32-bit, like WLM) with Visual C++: run in this folder.
setlocal
for /f "usebackq delims=" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set VS=%%i
if not defined VS (echo Visual C++ isn't installed. & exit /b 1)
call "%VS%\VC\Auxiliary\Build\vcvars32.bat" >nul || exit /b 1
cl /nologo /O1 /GS- /W3 /LD /MT esent.c /link /DEF:esent.def /OUT:esent.dll /NOLOGO || exit /b 1
del /q esent.obj esent.exp esent.lib 2>nul
echo Built esent.dll
