# TaoSync（飞牛 fnOS / 观影三件套 Webhook 联动二改版）

本项目基于开源项目 [dr34m-cn/taosync](https://github.com/dr34m-cn/taosync) 进行轻度二次开发，主要面向 **飞牛 fnOS / NAS 观影自动化三件套**（[PanSou](https://github.com/CVngineer/pansou) × [CloudSaver](https://github.com/CVngineer/cloudsaver) × **TaoSync**）场景，新增了受控外部 **Webhook 自动触发同步作业** 与管理后台配置能力。

> 完整的三件套全链路联动部署教程请参阅主入口仓库：[CVngineer/cloudsaver — 观影三件套配置与部署手册](https://github.com/CVngineer/cloudsaver/blob/main/docs/%E8%A7%82%E5%BD%B1%E4%B8%89%E4%BB%B6%E5%A5%97%E9%85%8D%E7%BD%AE%E4%B8%8E%E9%83%A8%E7%BD%B2%E6%89%8B%E5%86%8C.md)

---

## 一、核心二改特性

1. **受控 Webhook 外部触发接口（`POST /svr/noAuth/webhook/sync`）**
   - 使用独立于管理员登录会话的 **Webhook Bearer Token** 鉴权，避免将 TaoSync 管理员密码或 Cookie 暴露给外部调用方（如 CloudSaver / n8n）。
   - **最小权限安全边界**：外部请求仅能传入预置的数字 `jobId`，**不允许**在请求中篡改源路径、目标路径或同步模式；只有处于**启用状态**且被管理员勾选进**允许列表（Job 白名单）**的作业才允许触发。
2. **Web UI「自动触发」管理页**
   - 支持可视化开启/关闭自动触发、勾选允许外部触发的同步作业白名单、一键生成或轮换 Bearer Token（明文 Token 仅在生成/轮换当次展示一次，落库不存明文）。
   - 内置 Webhook 触发审计与单元测试覆盖（`tests/test_webhook*.py`）。
3. **通知模板与 Webhook 上下文增强**
   - 增强自定义通知 Webhook 的 JSON 转义与任务上下文渲染稳定性（`tests/test_notify_*.py`）。
4. **飞牛 fnOS / Docker 开箱即用优化**
   - 默认时区设为 `Asia/Shanghai`，提供可直接通过 `docker load` 导入的 `linux/amd64` 离线镜像归档（见 [Releases](https://github.com/CVngineer/taosync/releases)）。

---

## 二、快速部署（离线镜像版）

### 1. 下载并导入镜像

前往本项目 [Releases](https://github.com/CVngineer/taosync/releases) 下载 `taosync-fnos-amd64.tar`：

- **归档文件名**：`taosync-fnos-amd64.tar`
- **镜像标签**：`taosync-fnos:2026-11-09`
- **适用架构**：`linux/amd64`
- **SHA256**：`d37a1e853385bfd2252a387a1827d1eee0ee3b12f0781f461e38d806283924dd`

在 NAS Docker 图形界面选择“导入本地镜像”，或在终端执行：

```bash
docker load -i taosync-fnos-amd64.tar
```

### 2. 启动容器

使用仓库内的 `docker-compose.yml` 启动：

```bash
docker compose up -d
```

- **Web 管理端口**：`http://<NAS-IP>:8023`
- **持久化目录**：`/app/data`（保存 SQLite 数据库、存储引擎配置、作业与 Webhook 审计记录，请务必持久化挂载并妥善限制目录访问权限）
- **本地媒体库挂载**：若同步目标为 NAS 本地目录，请将宿主机媒体目录挂载进容器（例如 `- /vol1/1000/Media:/media`），并在 TaoSync 引擎中选择容器内路径 `/media`。

### 3. 从源码自行构建镜像（可选）

仓库保留了完整 Python 后端与 `web/` Vue 前端源码，可使用 `Dockerfile.fnos` 构建并自动运行单元测试：

```bash
docker build -f Dockerfile.fnos -t taosync-fnos:local .
```

---

## 三、Webhook 自动触发配置与协议说明

1. 登录 TaoSync 管理界面，先在 **引擎管理**（如 OpenList/AList 夸克挂载源 → NAS 本地目录）和 **作业管理** 中创建好同步作业：
   - 建议同步模式优先选用 **「仅新增」**，缩小源目录范围以提高扫描效率；
   - 外部触发作业的调用方式建议设为 **「仅手动」** 且保持作业为 **启用** 状态，记下该作业的数字 **Job ID**。
2. 先手动运行一次作业，确认源端读取与目标端落盘正常。
3. 进入左侧 **「自动触发」** 页面：
   - 在 **允许的作业** 中勾选目标作业；
   - 点击 **生成 Token**（或 **轮换 Token**），立即复制并妥善保存生成的明文 Token；
   - 打开 **启用自动触发** 并保存。

### 调用协议（供 CloudSaver / n8n 对接）

> **注意**：请严格按照以下 JSON 协议调用（`jobId` 必须为正整数 JSON 数值）：

```http
POST http://<TaoSync主机或容器名>:8023/svr/noAuth/webhook/sync
Authorization: Bearer <TAOSYNC_WEBHOOK_TOKEN>
Content-Type: application/json

{"jobId": 123}
```

命令行测试示例（请通过环境变量传入 Token，避免明文留在命令历史中）：

```bash
curl -i -X POST 'http://127.0.0.1:8023/svr/noAuth/webhook/sync' \
  -H "Authorization: Bearer ${TAOSYNC_WEBHOOK_TOKEN}" \
  -H 'Content-Type: application/json' \
  --data '{"jobId": 123}'
```

- 返回 `202`（`accepted` 或 `already_running`）：表示触发请求已通过校验并启动（或该作业正在运行），最终同步结果请以 TaoSync 任务记录和目标目录文件为准。
- 返回 `401`：缺少 Token 或 Token 不匹配。
- 返回 `403`：自动触发总开关未开启、目标作业未启用或不在白名单中。
- 返回 `400`：JSON 格式无效或 `jobId` 不是正整数。

---

## 四、观影三件套关联项目

- **[CVngineer/cloudsaver](https://github.com/CVngineer/cloudsaver)**：基于 v0.2.5 重度重构的网盘搜索、订阅追新、夸克离线与自动化联动中心（含三件套一键 `docker-compose.yml` 与完整部署手册）
- **[CVngineer/pansou](https://github.com/CVngineer/pansou)**：飞牛 fnOS 定制二改版 PanSou（含 `/admin` 管理后台与 Gying 搜索源接入）
- **[CVngineer/taosync](https://github.com/CVngineer/taosync)**：支持受控 Webhook 外部触发的 TaoSync 同步服务

---

## 五、开源协议与致谢

- 上游原项目：[dr34m-cn/taosync](https://github.com/dr34m-cn/taosync)（原始说明文档保留于 [README_UPSTREAM_ZH.md](./README_UPSTREAM_ZH.md) 与 [README_UPSTREAM.md](./README_UPSTREAM.md)）。
- 开源许可证：遵循上游项目的 **[GNU Affero General Public License v3.0 (AGPL-3.0)](./LICENSE)** 协议开源。
