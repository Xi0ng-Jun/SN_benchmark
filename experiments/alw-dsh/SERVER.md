# 服务器准入：只跑一题

**启动命令会产生真实模型调用。** 只从这份新代码包运行，保留可执行位；包不需要 `.git`。不要在旧 checkout 安装依赖、运行 `prepare.py` 或复用旧 state。该入口不启动 baseline、develop 或 exam。

1. 在同一台 Linux 主机上准备本地 Docker daemon、Compose v2，以及站点已验证的 `ssap-alw-agent:2.1.302`。准备几 GB 以上 scratch 与 Docker 镜像空间，另为 ALW verifier 留足磁盘、时间和内存。按站点机制在 shell **环境**中提供 `SSAP_GATEWAY`、`SSAP_UPSTREAM_KEY`；不要把值写进脚本、命令、截图或回传日志，不用 `bash -x`。
2. 只读自动发现 `~/autoalw/harness-builder/scenarios/alw/site.json` 的 `alw_repo`、`harbor`、`alw`。其他站点可设 `SITE_JSON`，或在无 site 文件时设置 `ALW_REPO` 并把 Harbor 0.24.0、`alw` 放入 PATH。入口尝试旧项目或 Harbor 的 Python 环境及系统 Python；自动发现失败可设 `HB_PYTHON=/绝对路径/python3`（≥3.12）。
3. 不需在宿主安装 Node 或 DSH。若允许联网且本地缺 Node 基础镜像，先执行：

```sh
docker pull node:24.20.0-bookworm-slim
```

4. 在**新代码包根目录**运行下面这一行。入口会在 `/localdata/$(id -un)/` 创建随机的私有目录，并打印 `R=...`。可改 `RUN_PARENT` 为已有 scratch 目录，或传一个**不存在**的绝对目录作为唯一参数。

```sh
./experiments/alw-dsh/server-check.sh
```

默认只有临时 Node 容器中的 npm 下载需要公网：校验 `@deepseek-ai/dsh@0.2.2-rc.3` tarball SHA-512，在本次 `R/npm` 安装，容器不挂操作者的 HOME 或旧项目。断网环境可先设 `CLI=/绝对路径/lib/node_modules/@deepseek-ai/dsh`，只读复用可信、同平台、独立 global-style 安装（不是 `dsh` 可执行文件、HOME 或 profile）；仍要预载两个基础镜像。CLI pin 不等于完整依赖锁，重放须保留实际 `context/runtime.tar`、其 SHA-256 和镜像 ID。

**执行与判断。** 入口离线 stage、真实 build 并在目标镜像做源码探针；随后用 `--network none` 运行路由、插件两个探针。全部通过才准入 OTA-5T 单道练习：入环境 → 空提交官方评分 → v0 运行及评分 → 同一提交重评 → 开发沙箱检查。请求模型固定为旧 ALW 场景使用的站点部署名（见 `solver-deployment.txt`），不使用族名 `deepseek-v4-1-flash` 发请求。两项离线探针也检查该部署名。报告区分请求和响应：响应只接受单一部署名、单一对应族名，或已在旧场景 950 次成功求解响应中核对的精确 ID `deepseek-v4-1-flash-261017`；空、混合或未经核对的日期后缀不通过。thinking 开启、effort=max；`--seconds 1800` 是 run 上限（含 900 秒预留），不是整次验收时限。失败即停，不降参，不自动重试。

先看 `R/phase`；构建、两个探针、正式 check 各有私有日志。在线步骤即使失败也会尝试生成 `R/evidence.json`。以最终退出码和报告判断，不以非零分或单独 `check.json.ok` 判断。没有真 GDS 就不声称已证实收卷；若检查不完整，保留目录并停在一题。不要分享原始 `state/`、NDJSON 或完整日志；只分享审阅过的脱敏报告。重新尝试必须使用新的 `R`。

## 不调用模型的独立收卷检查

在服务器仓库根运行 `python3 -B experiments/alw-dsh/receipt_check.py`。默认只读选择先前 64 次请求且 71 对工具调用的唯一检查；也可以传其绝对目录。新目录 `hb-dsh-receipt.*` 独立于旧状态。临时启动脚本只写规定位置，不启动 DSH 模型。真实 Harbor 收集后，调用未修改的官方评分器；只有返回的冻结副本与随机标记样本逐字节相同、评分器记录的 SHA-256 也一致才算收到。本检查不衡量分数，也不重写旧结论。
