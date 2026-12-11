# KnowOps Agent

企业知识库与工单处理 Agent。员工检索企业资料获取解答，问题未解决时确认工单，处理人员接单处理，员工确认关闭。

## 当前进度

- 前端：React + TypeScript 页面已接入真实接口，可在 [本地工单系统](http://127.0.0.1:8000/) 完成登录、组织选择、报修、分配、处理和关闭；见实操 06。

- 第一步：业务规格已完成，见 `项目文档/企业知识库与工单处理Agent_业务规格_v1.0.docx`。
- 第二步 2.1：数据库已启动并验证，PostgreSQL 与 pgvector 安装文件可用。
- 第二步 2.2：最小 FastAPI 后端已建立，存活和数据库就绪接口通过正常与故障场景验证。
- 业务数据层：当前 24 张应用表（含登录会话、文件暂存和成员邀请），迁移版本 `0009_uat_terminal_runs`；已准备两组织演示数据。
- 登录与权限：已实现登录、本人信息、组织选择、退出，以及工单、知识库、文档、私人会话、草稿与成员的受控查询。
- 工单流程：已实现普通表单创建与重复提交控制、管理员分配和转交、处理人员开始处理与回复、标记解决、提交人确认关闭或反馈未解决；每次写入检查版本并保存时间线与审计摘要。
- 附件与成员：截图真实校验、随表单确认、受权限控制的下载；成员角色和停用、最后管理员与未关闭工单保护、一次性邀请和接受页面均已接入。
- 知识库与检索：已接入建库、角色授权、PDF/DOCX/TXT/MD 版本上传、文本解析、带来源分块、本地 BGE 中文向量化、pgvector 余弦检索和受控原文下载；失败版本支持重试，新版本就绪后原子切换。
- AI 问答：已接入 DeepSeek `deepseek-flash` 适配、逐条结论引用与原文核验、资料不足拒答、生成后权限复查与页面联动；本机已通过授权开发示例的真实 API 和页面验收。新环境需要本地配置 `ANSWER_API_KEY`；见实操 10。引用存在不等于语义必然正确，仍需核对原文。
- 会话与 Agent 报修：已接入私人会话与消息保存、历史引用权限复查、缺失字段追问、草稿编辑和附件快照、24 小时有效期、指定版本人工确认建单、取消和复制、重复提交保护及租约中断恢复；入口为“服务助手”，见实操 11。
- 首版业务验收：2026-11-04 完成规格中的 24 个案例，后端回归 171 项通过、前端测试 4 项通过；真实 BGE/DeepSeek 与多人页面闭环另行验证。新增管理员运行摘要、建单结果查询及验收缺陷修复，见 [完整业务验收报告](项目文档/完整业务验收报告_2026-11-04.md)。该结论对应报告中的本地代码快照与验收范围。

## 从这里开始

1. 阅读 [第二步实施路线](项目文档/第二步_数据库与基础接口_实施路线.md)。
2. 按 [实操 01 启动数据库](项目文档/实操01_启动数据库.md) 操作。
3. 按 [实操 02 后端与健康接口](项目文档/实操02_后端与健康接口.md) 运行后端并学习实现。
4. 阅读 [实操 03 业务表与迁移](项目文档/实操03_业务表与迁移.md)，理解表关系 确认版本和数据库约束。
5. 按 [实操 04 登录组织与访问校验](项目文档/实操04_登录组织与访问校验.md)，在 Swagger 完成登录、选择组织和权限验证。
6. 按 [实操 05 工单创建与处理流程](项目文档/实操05_工单创建与处理流程.md)，使用三个角色走通工单处理与关闭。
7. 按 [实操 06 前端页面与接口联调](项目文档/实操06_前端页面与接口联调.md)，直接使用工单页面。
8. 按 [实操 07 附件与成员管理](项目文档/实操07_附件与成员管理.md)，使用截图上传和管理员的成员管理、邀请功能。
9. 按 [实操 08 知识库管理与文档上传](项目文档/实操08_知识库管理与文档上传.md)，准备后续解析与检索所需资料。
10. 按 [实操 09 文本解析分块与向量检索](项目文档/实操09_文本解析分块与向量检索.md)，启动处理进程并检索真实文档片段。
11. 按 [实操 10 带引用的 AI 答案生成](项目文档/实操10_带引用的AI答案生成.md)，填写本地 DeepSeek 密钥、重启后端并体验引用问答。
12. 按 [实操 11 会话与 Agent 报修确认](项目文档/实操11_会话与Agent报修确认.md)，走通会话、草稿人工确认建单及中断恢复。

## 文件说明

| 文件 | 作用 |
| --- | --- |
| `compose.yaml` | 本地 PostgreSQL 16 与 pgvector 环境，包含健康检查和持久化卷 |
| `.env.example` | 可提交到仓库的环境变量样例，不含真实密码 |
| `.env` | 初始化脚本生成的本地配置，不提交到仓库 |
| `scripts/init-dev-env.ps1` | 生成随机本地密码，不覆盖已有配置 |
| `scripts/check-db.ps1` | 验证数据库能执行 SQL，检查 vector 扩展是否可用 |
| `scripts/check-db.sql` | 可直接阅读的验证 SQL，只查询，不建业务表 |
| `backend/app/main.py` | FastAPI 应用工厂及数据库资源生命周期 |
| `backend/app/core/config.py` | 从项目根目录读取并验证本地配置 |
| `backend/app/db/session.py` | 异步连接池 会话工厂和有超时限制的实际数据库检查 |
| `backend/app/api/routes/health.py` | 存活与就绪接口 |
| `backend/app/api/routes/auth.py` | 登录、组织选择、本人信息和退出 |
| `backend/app/api/access.py` | 会话认证、有效成员与角色校验、资源查询范围 |
| `backend/app/api/routes/knowledge.py` | 知识库、文档、授权、版本和原文接口 |
| `backend/app/api/routes/retrieval.py` | 失败版本重试与权限过滤后的向量检索 |
| `backend/app/services/text_processing.py` | 文本提取和带页码、章节的重叠分块 |
| `backend/app/services/embeddings.py` | 固定模型快照的本地 CPU 推理 |
| `backend/app/services/indexing.py` | 持久化任务租约和文档版本原子发布 |
| `backend/app/worker.py` | 独立文档处理进程与模型准备入口 |
| `backend/app/api/routes/resources.py` | 私人会话与草稿的受控查询 |
| `backend/app/api/routes/tickets.py` | 工单查询、创建与显式状态操作接口 |
| `backend/app/schemas/tickets.py` | 工单字段校验和请求响应结构 |
| `backend/app/services/tickets.py` | 工单权限、事务、重复提交控制、版本校验与事件记录 |
| `backend/migrations/versions/0004_auth_sessions.py` | 登录会话表及停用、改密时的会话撤销 |
| `backend/scripts/check_auth.py` | 对运行中的后端验证完整登录流程，不输出密码或令牌 |
| `backend/scripts/check_ticket_workflow.py` | 创建一张验收工单并完成处理、重开、转交与关闭，保留可查看的历史 |
| `backend/scripts/configure_api_database.py` | 配置独立应用账号，保留已有密码，不创建业务表 |
| `scripts/setup-backend.ps1` | 准备 Python 3.12 独立环境并按锁定版本安装依赖 |
| `scripts/run-backend.ps1` | 启动本机开发接口 |
| `scripts/check-api.ps1` | 通过真实 HTTP 验证运行中的接口 |

`knowops_admin` 仅用于本地初始化、迁移和测试建库；后端使用独立的 `knowops_app`。迁移按表授予必要的读写权限，应用账号不能迁移结构。员工与管理员等业务角色通过组织成员关系管理，与数据库账号权限是两套概念。资源访问限制由后端查询条件执行，当前未启用 PostgreSQL 行级安全策略（RLS）。

## 快速运行

前端首次准备执行 `npm.cmd --prefix frontend ci` 和 `npm.cmd --prefix frontend run build`，然后启动后端；日常访问 `http://127.0.0.1:8000/`。开发前端时可另开终端执行 `npm.cmd --prefix frontend run dev`，使用 5173 端口。

在 PowerShell 中进入项目目录后执行；初次运行请先阅读实操文档，命令不包含代码框边界标记。

```powershell
.\scripts\setup-backend.ps1
.\.venv\Scripts\python.exe .\backend\scripts\configure_api_database.py
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe backend/scripts/seed_demo.py
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --app-dir backend --reload --reload-dir backend/app --host 127.0.0.1 --port 8000
```

在第二个终端运行 `scripts/check-api.ps1`，或访问 `http://127.0.0.1:8000/docs`。

文档处理需要独立终端：在项目根目录执行 `Set-Location backend`，首次执行 `..\.venv\Scripts\python.exe -m app.worker --prepare-model` 下载固定版本模型，之后运行 `..\.venv\Scripts\python.exe -m app.worker`。后端和处理进程正常运行时均从本地缓存读取模型，不下载模型、不调用外部推理服务。详见实操 09。

## 检查与测试

```powershell
.\.venv\Scripts\python.exe -m ruff check backend
.\.venv\Scripts\python.exe -m ruff format --check backend
Set-Location backend
..\.venv\Scripts\python.exe -m pytest -q
```

默认跳过依赖真实数据库的集成测试。设置 `$env:KNOWOPS_RUN_DB_TESTS = '1'` 后，会验证实际应用账号、不可用端口以及业务约束和访问权限。业务测试创建随机命名的独立测试库，在其中写入测试数据并验证迁移升降级，完成后删除该测试库；不修改主业务库的数据，也不停止数据库。

问答与报修的固定样本在 `backend/evals/`，共 32 条问答和 22 条报修。下面的命令用当前提示词、引用校验和一条宽松基线做对照，并把结果写到 `backend/evals/results`。未配置答案模型时不会发请求。样本结果不是线上准确率。

```powershell
.\.venv\Scripts\python.exe backend/scripts/run_eval.py
.\.venv\Scripts\python.exe backend/scripts/run_eval.py --suite retrieval
```

检索在组织和当前版本过滤之后，融合向量候选与中文二元组候选。`--suite retrieval` 只比较这三种召回，不调用答案模型。

