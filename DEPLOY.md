# 部署说明

本项目是 **Python 应用**（Streamlit 前端 + FastAPI 后端 + SQLite），一键部署（静态 / Node.js）
不适用于完整系统。这里给出三条可用路径。

## 零、立即体验（本地可交互界面）

双击运行 `start.ps1`，或在项目根目录执行：

```powershell
py -m streamlit run ui/main.py --server.port 8501
```

浏览器打开 **http://127.0.0.1:8501** 即可使用完整可交互界面（无需启动后端，前端会自动进入
本地直连模式；首次运行会自动建库）。

界面支持的交互能力：
- **一句话智能组卷**：输入如「五年级上册，小数乘法单元，复习用，侧重应用题」→ 自动解析为
  年级 / 单元 / 学习阶段 / 难度 / 题型参数，可一键生成；
- **精确配置组卷**：年级、学期、**学习阶段（初学 / 复习 / 深入，一键联动难度与题型）**、
  **单元级细选**、难度占比滑块、题型题量与分值、遗传算法参数；
- **多套 A/B 对比生成**：一次出 2–3 套，按覆盖率 / 质量 / 适应度智能推荐最优版本；
- **试卷质量雷达图 + AI 智能点评**：覆盖、难度拟合、质量、校验、适应度五维可视化与文字评析；
- 试卷库、试题库、知识点体系浏览，Word / PDF 一键导出。

## 一、成果展示页（已部署，公开）

- 页面：静态单文件，内容为系统架构、组卷流程、真实生成的样例试卷、实验数据与知识点覆盖。
- 生成命令：`py scripts/build_static_demo.py`（输出 `dist/index.html`）
- 适合答辩前提交给老师预览、写进论文附录链接。

## 二、Streamlit Community Cloud（免费公开访问）

前置：把整个项目推到 GitHub 公开仓库（不要提交 `.env`、`data/paper.db`）。

1. 打开 https://share.streamlit.io ，用 GitHub 账号登录并授权。
2. New app → 选择仓库与分支 → **Main file path 填 `ui/main.py`**。
3. Advanced settings → Python version 选 3.11 或 3.12。
4. Deploy，等待依赖安装完成即可获得 `https://xxx.streamlit.app` 公开地址。

说明：
- 云上没有 FastAPI 后端，前端会自动进入 **本地直连模式**（`LOCAL_MODE`），
  直接调用 `app/` 中的业务函数，功能与本地一致（组卷、题库、导出 Word/PDF）。
- 想强制关闭接口探测，可在 Secrets 或环境变量里设置 `LOCAL_MODE=1`。
- 云实例磁盘是临时的，试卷与题库在重启后会重置；如需持久化，可把 `DB_PATH` 指向挂载盘或改用云数据库。
- 需要真实大模型时，把 `LLM_PROVIDER=doubao`、`ARK_API_KEY`、`ARK_MODEL` 写进 Streamlit Secrets：
  ```toml
  LLM_PROVIDER = "doubao"
  ARK_API_KEY = "你的密钥"
  ARK_MODEL = "doubao-seed-1-6-250615"
  ```
  `app/config.py` 读取的是环境变量，Secrets 需要在入口处导出为环境变量，或在 `.streamlit/secrets.toml`
  中同名配置后由 Streamlit 注入（本地调试时也可直接放在 `.env`）。

## 三、自有云服务器（完整前后端）

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
nohup python -m uvicorn app.api:app --host 127.0.0.1 --port 8000 &
nohup streamlit run ui/main.py --server.port 8501 --server.address 127.0.0.1 &
```
再用 Nginx 反向代理 8501（并把 `/api/` 转发到 8000），配置 HTTPS 证书即可对外访问。

## 环境变量一览

| 变量 | 说明 | 默认 |
|---|---|---|
| `LLM_PROVIDER` | `mock` / `doubao` / `openai` | `mock` |
| `ARK_API_KEY` | 火山方舟密钥 | 空 |
| `ARK_MODEL` | 接入点 ID 或模型名 | `doubao-seed-1-6-250615` |
| `ARK_BASE_URL` | 方舟接口地址 | `https://ark.cn-beijing.volces.com/api/v3` |
| `DB_PATH` | SQLite 路径 | `data/paper.db` |
| `API_BASE` | 后端地址（接口模式） | `http://127.0.0.1:8000` |
| `LOCAL_MODE` | `1` 时强制本地直连 | 自动探测 |

