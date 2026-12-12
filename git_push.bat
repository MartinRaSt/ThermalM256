@echo off
rem Stage all changes, commit and push to GitHub (origin).
rem Usage: git_push.bat ["commit message"]
cd /d "%~dp0"

set "MSG=%~1"
if "%MSG%"=="" set "MSG=Update %DATE% %TIME%"

git add -A || goto :error
git diff --cached --quiet && (
    echo Nothing to commit.
) || (
    git commit -m "%MSG%" || goto :error
)
git push -u origin main || goto :error
echo Done.
exit /b 0

:error
echo ERROR: git command failed.
exit /b 1
