# Windows 开发工具清单

本机已完成工具安装。下表供新环境准备使用，扩展服务按阶段接入。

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

## V0.1 本地启动

在 FCPT 根目录执行。准备已有的本机 fcpt 数据库，迁移用户需有 public 建表权限。默认 postgres，可用 FCPT_USER 指定。密码在终端隐藏输入，进程结束后失效。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m backend.start
```

另开一个终端，在项目根目录执行以下命令。已有依赖时只需启动两个服务。

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

浏览器打开 http://127.0.0.1:5173 ，接口文档在 http://127.0.0.1:8000/docs 。当前为本机单进程开发环境，数据库迁移与应用暂用同一账号。后续压测前分离应用与只读对账权限。

## V0.5 本地监控

使用现有 fcpt-prometheus 和 fcpt-grafana 容器。Docker Desktop 启动后执行 docker start fcpt-prometheus fcpt-grafana。首次配置新建的同名专用容器时，在项目根目录执行以下步骤（会替换该容器默认采集配置）。

```powershell
docker cp monitoring/prometheus.yml fcpt-prometheus:/etc/prometheus/prometheus.yml
docker exec fcpt-prometheus promtool check config /etc/prometheus/prometheus.yml
docker exec -u 0 fcpt-grafana mkdir -p /etc/grafana/fcpt
docker cp monitoring/dashboard.json fcpt-grafana:/etc/grafana/fcpt/dashboard.json
docker cp monitoring/source.yml fcpt-grafana:/etc/grafana/provisioning/datasources/fcpt.yml
docker cp monitoring/provider.yml fcpt-grafana:/etc/grafana/provisioning/dashboards/fcpt.yml
docker restart fcpt-prometheus fcpt-grafana
```

在 Prometheus 查询 fcpt_rss 验证采集，Grafana 数据源 UID 为 fcpt-prom，仪表板 UID 为 fcpt。
