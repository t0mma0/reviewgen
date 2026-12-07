# 部署到公网

这个项目是 Flask + SQLite。GitHub Pages 只能托管静态页面，不能运行上传、登录、社区等功能，所以需要用支持 Python 的平台从 GitHub 仓库部署。

## 方式 A：Render（推荐，免费）

1. 把仓库推到 GitHub；
2. 打开 [Render](https://render.com/)，用 GitHub 登录；
3. New → Web Service → 选择本仓库；
4. Render 会自动读取根目录的 `render.yaml`；
5. 部署完成后得到 `https://<service>.onrender.com`。

免费实例会在 15 分钟无访问后休眠，且本地磁盘是临时的：重新部署/重启会清空 SQLite 和上传文件。长期使用请在 Render 挂载 Persistent Disk，或把数据库换成外部 Postgres。

## 方式 B：GitHub Codespaces（只需 GitHub 账号）

仓库已带 `.devcontainer/devcontainer.json`：

1. 仓库页面 Code → Codespaces → Create codespace；
2. 等待 `pip install` 和 Flask 启动；
3. 在 Ports 面板把 8765 端口设为 Public；
4. 得到 `https://<codespace>-8765.app.github.dev`。

Codespace 停止后网址不能直接访问，重新启动同一个 Codespace 后恢复；工作区磁盘会保留数据。

## 通用启动

```bash
pip install -r requirements.txt
DATA_DIR=./data HOST=0.0.0.0 PORT=8765 python app.py
```

生产环境：

```bash
gunicorn --workers 1 --threads 4 --timeout 180 --bind 0.0.0.0:8000 app:app
```

`DATA_DIR` 用来指定 SQLite、上传文件和导出文件的位置；容器平台请把它指向持久卷。
