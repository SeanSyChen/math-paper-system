# 一键启动：先起后端接口（8000），再起前端界面（8501）
# 用法：在项目根目录右键“使用 PowerShell 运行”，或执行  .\start.ps1

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

# 首次运行自动建库并安装依赖（依赖已安装时会很快跳过）
py -c "from app import db; db.init_db()"

Write-Host "启动 FastAPI 后端: http://127.0.0.1:8000  (文档: /docs)" -ForegroundColor Cyan
Start-Process -FilePath "py" -ArgumentList "-m","uvicorn","app.api:app","--host","127.0.0.1","--port","8000"
Start-Sleep -Seconds 3

Write-Host "启动 Streamlit 前端: http://127.0.0.1:8501" -ForegroundColor Cyan
Start-Process -FilePath "py" -ArgumentList "-m","streamlit","run","ui/main.py","--server.port","8501"
Start-Sleep -Seconds 4
Start-Process "http://127.0.0.1:8501"

Write-Host "已启动。关闭时请结束对应的 python 进程。" -ForegroundColor Green

