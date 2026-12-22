# FCPT 后端需求

## 1. 运行与业务边界

本机单实例，浏览器和独立 k6 进程通过相同的 HTTP/JSON 接口抢购。每次运行创建独立库存，单商品、单价固定、每人限一件。测试用户由预置 ID 表示。服务仅监听回环地址，控制端只接受预设脚本和有上限的参数。

每次只允许一个活动场次。状态依次为 READY → RUNNING → DRAINING → CHECKING → FINISHED。启动失败或运行中断记 ABORTED。停止时先关闭新请求入口，停止发压，等待在途事务结束，再读取一致快照。排空超时或服务重启导致证据缺失时记录原因，判定为证据不足。历史场次只读，复跑生成新 ID。

## 2. PostgreSQL 数据模型

| 表 | 关键字段与约束 |
| --- | --- |
| runs | run_id 主键，场景、模式、配置快照、初始库存、状态、起止时间。初始库存为非负整数 |
| inventory | run_id 主外键，remaining 非负。每轮仅一行，创建场次时与 runs 一起提交 |
| purchases | purchase_id 主键，run_id 外键，user_id、request_id、提交记录时间。分别对 (run_id,user_id) 和 (run_id,request_id) 建唯一约束 |

库存与购买记录在同一事务中修改。首版用 READ COMMITTED，先锁定本轮库存行，再依次核查请求归属、既有购买、剩余库存。新购买扣一件并插入记录，提交后才返回成功。任何写入失败均回滚。相同请求 ID 绑定其他用户时拒绝。请求 ID 只持久化成功购买，售罄时库存不再补充。

这个基线会让同一库存行上的写入排队。性能实验记录锁等待，后续可在相同负载下比较条件更新方案。

## 3. 接口契约

以下路径统一加 /api。时间用 UTC，延迟用毫秒。错误体包含 code、message 和关联 ID。

| 方法与路径 | 输入与行为 |
| --- | --- |
| POST /runs | scenario、mode（manual/load）、stock、用户数及场景参数。返回 201、run_id 和冻结配置。非法参数 422，存在活动场次 409 |
| POST /runs/{id}/start | READY 时开启入口，load 模式启动压测。返回 202，重复启动 409 |
| GET /runs/{id} | 状态、场景、库存快照、采样时间和结束原因。未知场次 404 |
| POST /runs/{id}/buy | user_id、request_id。返回 run_id、user_id、request_id、code 和可选 purchase_id |
| POST /runs/{id}/stop | 返回 202，重复停止沿用当前状态。自动场景完成后同样排空 |
| GET /runs/{id}/metrics?after=N | 按递增序号返回缺失采样桶、最新游标和是否截断 |
| GET /runs/{id}/report | 两类结论、证据完整性、差异明细与归档文件列表。未完成 202 |

购买接口 201 CREATED 表示新购买。200 REPLAY 表示同一请求重试，200 ALREADY_BOUGHT 表示同一用户更换请求 ID，两者均返回原购买 ID。200 SOLD_OUT 表示正常售罄。409 表示场次未开放或请求归属冲突，422 表示非法输入。服务异常返回 5xx，客户端超时按结果未知记录。

## 4. 可观察性

购买入口登记在途数，在所有退出路径回收。每秒输出当前值与桶内峰值，短突发也保留峰值。控制接口流量单独计数。服务进程 CPU 按主机逻辑核数归一到 0–100%，内存用 RSS MiB。单独标注数据库锁等待会话数和采样时间。采集失败返回空值与原因。压测器的客户端延迟与服务端处理耗时分别记录。

## 5. 已确认架构与 V0.1 实现边界

场次创建时冻结 strategy，首版只开放 postgres。V0.7 增加 redis_pg，Redis 原子预扣，PostgreSQL 提交决定购买成功。按场次和请求标识预扣，确定回滚后仅补偿一次，提交结果未知先查库。重建期间关闭入口，核对预扣、余量和购买记录后再恢复。两种策略共用购买契约。

V0.1 仅实现 POST /api/runs（输入 stock，整数 0 至 1000000，固定 F01/manual）、GET /api/runs/active（run 为对象或 null）、GET /api/runs/{run_id} 和 POST /api/runs/{run_id}/cancel。取消仅允许 READY → ABORTED，保留记录。错误使用 FastAPI detail。启动、购买、压测与报告按后续版本交付。

[迁移 001](../db/migrations/001_baseline.sql) 用部分唯一索引限制活动场次，库存表通过组合外键绑定初始库存，购买记录引用库存场次。创建场次与库存同事务提交。迁移按文件名排序、事务加锁、记录校验和，已应用文件保持只读，变更追加新脚本。

## 6. 研发过程记录

### V0.1 · 2026-12-22 · 数据关系与事务设计

```mermaid
erDiagram
    RUNS ||--|| INVENTORY : initializes
    INVENTORY ||--o{ PURCHASES : records
    RUNS {
        uuid run_id PK
        text scenario
        text mode
        text strategy
        jsonb config
        int stock
        text status
        timestamptz created_at
        timestamptz started_at
        timestamptz ended_at
        text end_reason
    }
    INVENTORY {
        uuid run_id PK,FK
        int stock FK
        int remaining
    }
    PURCHASES {
        uuid purchase_id PK
        uuid run_id FK
        text user_id
        uuid request_id
        timestamptz created_at
    }
```

图中一对一是业务要求。库存主键保证每轮至多一条，创建事务负责保证每轮都有一条。inventory 重复保存 stock，使 CHECK 能在同一行验证剩余量上下界。组合外键 (run_id, stock) 保证初始值与 runs 一致。purchases 的用户唯一和请求唯一均以场次为范围。独立的 fcpt_migrations 表记录文件名、摘要和执行时间。

```mermaid
sequenceDiagram
    participant UI as 场次页
    participant API as FastAPI
    participant DB as PostgreSQL
    UI->>API: POST /api/runs
    alt stock 非整数或超出 0 至 1000000
        API-->>UI: 422
    else 参数合法
        API->>DB: 在事务中插入 READY 场次
        alt 活动场次唯一索引冲突
            DB-->>API: 无新增行
            API-->>UI: 409
        else 创建成功
            API->>DB: 插入库存并联查场次
            alt 事务成功提交
                API-->>UI: 201 和场次快照
            else 写入失败
                API->>DB: 回滚事务
                API-->>UI: 503
            end
        end
    end
    UI->>API: GET /api/runs/active
```

**状态边界**　当前可创建 READY，并通过条件更新从 READY 取消为 ABORTED。取消写入结束时间和原因，释放活动场次名额，保留原库存与记录。其余状态仅在表约束中预留。当前每个请求单独建立连接，后续做性能基准时需记录连接方式，避免把建连成本归因到库存锁。

### V0.2 · 2026-12-22 · 手动抢购事务

```mermaid
sequenceDiagram
    participant U as 商品页
    participant A as FastAPI
    participant D as PostgreSQL
    U->>A: 用户 ID 与请求 UUID
    A->>D: 事务内共享锁定场次，确认 RUNNING
    A->>D: 排他锁定同场库存行
    A->>D: 依次检查请求归属、用户购买、余量
    alt 首次且有库存
        A->>D: 库存减一并插入购买
        D-->>A: 提交
        A-->>U: 201 CREATED
    else 重试、已购、售罄或归属冲突
        A-->>U: 返回原购买号、售罄或 409
    end
```

手动场次通过 start 从 READY 进入 RUNNING。stop 取得场次排他锁，等待持共享锁的购买事务结束，直接提交 FINISHED。重复停止返回原终态。自动压测才需分阶段排空、对账。始终先锁场次再锁库存，READ COMMITTED 下等待库存锁后再单独查询购买记录，避免使用旧快照。写入失败回滚，响应丢失可在开放期按原请求重试。

### V0.3 · 2026-12-22 · 场景标识

创建场次允许可选 scenario，默认 F01，另接受 C01、C02-same 和 C02-distinct。当前由外部脚本驱动，模式仍为 manual。场次表保留场景标识，便于将数据库快照与报告关联。

### V0.4 · 本机 k6 调度

```mermaid
sequenceDiagram
    participant UI as 控制台
    participant API as 单进程 FastAPI
    participant K as k6
    participant DB as PostgreSQL
    UI->>API: POST /api/load 选择模板和倍率
    API->>DB: 原子创建 RUNNING 场次和足额库存
    API->>K: 固定脚本和本机地址
    K->>API: 每次迭代一次购买
    UI->>API: GET /api/load 查询最近场次
    K-->>API: 逐请求事件与丢弃迭代数
    API->>DB: 等待购买事务并写入终态
```

仅单实例运行。活动场次唯一索引防止与手动实验重叠。POST /api/load/{id}/stop 中止本轮并标记 ABORTED。控制端只接收预设场景和有限倍率。进程异常退出时保留日志，缺少摘要不可判成功。

### V0.5 · 单进程采样
```mermaid
flowchart LR
    A[购买处理计时与计数] --> B[每秒聚合]
    C[psutil 主机和进程] --> B
    D[pg_stat_activity] --> B
    B --> E[GET /api/load]
    B --> F[GET /metrics]
    G[Prometheus] --> F
    H[Grafana] --> G
```

购买处理计时覆盖进入业务函数至提交结束，排除请求解析、线程排队和网络。服务端每秒计算完成率、在途峰值与 P95/P99。CPU 按逻辑核数归一化。使用独立自动提交连接统计 fcpt 库中除采集器自身之外的会话及锁等待。锁等待为瞬时采样，短等待可能漏采。指标无场次标签，按时间窗关联。
