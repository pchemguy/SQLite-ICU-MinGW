@echo off
setlocal
pushd "%~dp0" || exit /b 1
pytest --ignore=test_vec1_slow.py %*
set "STATUS=%ERRORLEVEL%"
popd
exit /b %STATUS%
