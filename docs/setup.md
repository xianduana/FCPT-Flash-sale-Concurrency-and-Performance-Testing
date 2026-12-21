# Windows 开发工具清单

本轮仅规划。当前终端可找到 Git 和 Python 3.14，未从 PATH 找到 node、npm、psql、k6、docker。已安装但未配置 PATH 的工具需另外核对。

| 阶段 | 工具 | 用途 |
| --- | --- | --- |
| 基础 | Git、VS Code、Python 3.14 和 venv | 版本管理、编辑与隔离 Python 依赖 |
| 后端 | PostgreSQL 服务端及 psql | 本机数据库、事务、行锁和只读对账。建立独立 fcpt 数据库，应用账号可写，对账账号只读 |
| 后端项目依赖 | FastAPI、Uvicorn、psycopg、psycopg_pool、psutil | HTTP 服务、连接池、进程采样。安装到项目虚拟环境 |
| 前端 | Node.js LTS 和 npm | 构建前端，项目内安装 Vue 3、TypeScript、Vite、ECharts |
| 测试 | pytest、HTTPX、Grafana k6 | 前两项安装到 Python 虚拟环境，k6 作为独立命令行工具安装 |
| 可选 | DBeaver 或 pgAdmin | 查看表与锁等待，任选一个 |
| 可选 | Docker Desktop 与 WSL 2 | 用容器运行 PostgreSQL 时采用，可省去原生数据库服务 |
| 扩展 | Redis、Prometheus、Grafana | 分别用于缓存或预扣库存对照实验、历史指标采集和跨轮可视化。首版使用 PostgreSQL 和内置看板 |

推荐先准备数据库与 Python 环境，再装 Node.js，进入并发阶段前装 k6。数据库连接串保存在本地环境变量中，控制台和归档均需隐藏密码。开发阶段固定依赖版本并在报告中记录数据库连接池大小、服务进程数及压测工具版本。
