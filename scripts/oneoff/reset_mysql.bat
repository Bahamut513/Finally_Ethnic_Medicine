@echo off
setlocal EnableExtensions
set "BIN=D:\mysql-8.0.46-winx64\bin"
set "DATADIR=D:\mysql-8.0.46-winx64\data"
set "CFG=D:\mysql-8.0.46-winx64\my.ini"
set "LOG=D:\minyao\New_Ethnic_Medicine\mysql_reset.log"

echo [%date% %time%] ===== reset begin ===== > "%LOG%"

echo [%date% %time%] Step 1: stop MySQL service >> "%LOG%"
net stop MySQL >> "%LOG%" 2>&1

call :wait_port_free 30
if errorlevel 1 (
    echo [%date% %time%] ERROR: port 3306 still busy after stop, aborting >> "%LOG%"
    goto :fail
)
echo [%date% %time%] port 3306 is free >> "%LOG%"

echo [%date% %time%] Step 2: start temp mysqld (skip-grant-tables) >> "%LOG%"
start "mysqld-tmp" /b "%BIN%\mysqld.exe" --defaults-file=%CFG% --skip-grant-tables --skip-log-bin --bind-address=127.0.0.1 --port=3306 --log-error="%DATADIR%\reset-tmp.err"

call :wait_server_up 40
if errorlevel 1 (
    echo [%date% %time%] ERROR: temp server failed to start >> "%LOG%"
    goto :fail
)
echo [%date% %time%] temp server is up >> "%LOG%"

echo [%date% %time%] Step 3: reset root password to 123456 >> "%LOG%"
"%BIN%\mysql.exe" --protocol=TCP -h127.0.0.1 -P3306 -uroot -f -e "FLUSH PRIVILEGES; ALTER USER 'root'@'localhost' IDENTIFIED WITH mysql_native_password BY '123456'; SELECT User,Host,plugin FROM mysql.user WHERE User='root';" >> "%LOG%" 2>&1

echo [%date% %time%] Step 4: shutdown temp server >> "%LOG%"
"%BIN%\mysqladmin.exe" --protocol=TCP -h127.0.0.1 -P3306 -uroot shutdown >> "%LOG%" 2>&1

call :wait_port_free 30
if errorlevel 1 (
    echo [%date% %time%] WARNING: port still busy, will attempt restart anyway >> "%LOG%"
)

echo [%date% %time%] Step 5: restart MySQL service >> "%LOG%"
net start MySQL >> "%LOG%" 2>&1

echo [%date% %time%] ===== reset done ===== >> "%LOG%"
exit /b 0

:wait_port_free
set /a N=0
:pf_loop
set /a N+=1
netstat -ano | findstr ":3306" | findstr "LISTENING" >nul 2>&1
if errorlevel 1 exit /b 0
if %N% GEQ %1 exit /b 1
timeout /t 2 /nobreak >nul
goto :pf_loop

:wait_server_up
set /a N=0
:su_loop
set /a N+=1
"%BIN%\mysqladmin.exe" --protocol=TCP -h127.0.0.1 -P3306 -uroot ping >nul 2>&1
if not errorlevel 1 exit /b 0
if %N% GEQ %1 exit /b 1
timeout /t 2 /nobreak >nul
goto :su_loop

:fail
echo [%date% %time%] FAILED - see log >> "%LOG%"
exit /b 1
