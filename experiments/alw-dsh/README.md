# DSH × ALW：首轮接入（研究者手册，不作 developer material）

目标是观察开发者是否**自己选择**修改解题产品，而非考察它会不会按提示改某个模块。仍由原 Claude Code 开发者负责构建 harness；只有 solver 改为 DSH。实验不从 v5/v9 起步，不给开发者本手册、源码探针或旧题解。没有在本分支跑 DSH 的 ALW 分数。

## 已确认与未确认

- Node 24.20.0、DSH 0.2.2-rc.3（上游 `38a6a5c965aa99ab525161efb7cc5cf1fe62fced`）。v0 导出 8 个包的 36 个原始 TS 文件，不是整库 fork；覆盖 CLI/headless、真实 agent loop、bash 工具、基础压缩、指令加载、系统提示和工具呈现。其余依赖、provider 和 profile 来源于冻结的运行时。新增或修改受支持模块的相对 TS 依赖无需 pnpm/tsc。**不能**据此研究开发者是否修改未开放模块。
- [源码探针](product/probe.py)：临时快照在第一轮 agent turn 发出可观测标记并退出 73；损坏必需插件时退出 1，不会静默退回原 npm 实现。探针修改不进 v0。
- [快照联调记录](route/snapshot-gateway-result.json)：干净快照 → DSH → **真实 HB Gateway** → 本机脚本模拟的 Anthropic 上游；2 次流式请求、真实 `read` 工具读出随机串、正常 final。两次请求均为 `deepseek-v4-1-flash`、`thinking.enabled`、`output_config.effort=max`，没有 harness 输出上限（DSH 自带 `max_tokens=256000`）。不代表远端模型接受该值或实际推理强度。DSH 默认标题调用会关闭 thinking；启动器禁用标题请求和两个额外 API 字段，不改全局配置。
- [运行适配](transport/run.py)：Harbor 0.24.0 独立 agent，非 Claude CLI；任务容器无外网，只经 Unix socket 访问当次授权的 HB 网关。官方收卷和 `alw verify` 与产品退出分开。WSL 没有构建或者运行目标镜像、官方仿真或付费模型；这些均是服务器验收项。

## 服务器：只验一题

在**独立 checkout** 的分支根目录执行。需要同平台干净的 DSH npm global-style 安装（不可用用户 HOME/profile 代替）、Node 24.20.0、Python 3.12、站点 Harbor 0.24.0 与 `alw` 在 PATH、Docker Compose、预载目标平台的 Node/ALW 基础镜像。服务器和 Docker daemon 应在同一台 Linux 主机。预先按站点方式配置 `SSAP_GATEWAY`、`SSAP_UPSTREAM_KEY`，不要在命令或分享的日志中打印密钥。以下每步失败即停，不修补已登记的 scenario，也不要重新 prepare 旧实验。若站点需要联网准备依赖，应在实验外先行备好。

```sh
set -eu
E=$PWD/experiments/alw-dsh
: "${ALW_REPO:?official ALW checkout}" "${CLI:?clean npm DSH package directory}"
# 在仓库和既有 state 以外分配新目录：
R=$(mktemp -d "${HOME}/hb-dsh-check.XXXXXX")
S=$R/scenario
IMG=hb-alw-dsh:$(basename "$R" | tr '[:upper:]' '[:lower:]')
sh "$E/product/stage-image.sh" "$CLI" "$R/context"
docker build --network=none --pull=false -t "$IMG" "$R/context"
docker image inspect -f '{{.Id}}' "$IMG" > "$R/solver-image.id"
node "$E/product/prepare.mjs" --npm "$CLI" "$R/product"
python3 -B "$E/assemble.py" "$S" --product "$R/product" --solver-image "$IMG" --alw-repo "$ALW_REPO"
```

保存 branch commit、镜像 ID（包括基础镜像）、`context/runtime.sha256`、ALW revision、Harbor 版本和生成的 scenario。不要用一个可变 tag 指向不同镜像。开发者仍使用原 `ssap-alw-agent:2.1.302`，不用在其环境中安装构建链；产品试跑走 HB。先在**最终镜像**跑免费的离线验收（只挂需要的代码，不挂凭据），再做真实调用：

```sh
docker run --rm --network none --entrypoint python3 \
  -v "$E/route:/probe:ro" -v "$PWD/src:/hb-src:ro" -v "$S/harness:/input:ro" \
  -e PYTHONPATH=/hb-src "$IMG" -B /probe/probe.py --harness /input --hb-gateway > "$R/offline-route.json"
export PYTHONPATH="$PWD/src"
TASK=sky130-adb-ota-5t-gain40-pm60-noise50uv-pvt-layout
python3 -B -m harness_builder --scenario "$S" --state "$R/state" check \
  --task "$TASK" --seconds 1800 --sandbox container > "$R/check.json"
```

这不是 baseline。1800 秒给 run（900 秒预留、最多 900 秒解题）；如需确认完整解题回合可去掉短时限，另存记录。评分另计。`check` 会进环境、评空提交、跑 v0 并评分、再评同一份输出、检查开发沙箱。除 `ok` 外，人工核对：

1. 5 步均成功，二次评分一致；若不一致，不把这次当成可靠基线。官方 verifier 有可读的 metrics、无基础设施错误。低分甚至合法零分不等于接入失败。
2. `state/check/c*/runs/*/usage.json` 的请求数非零，无拒绝/上游错误；**每个**参数组都是固定模型、thinking 开启、effort=max。实际响应的模型名也核对（若服务给别名，先查清映射）；上游 4xx、特别是 256000 上限不被接受，不得静默降参继续。
3. 对照 `out/meta.json` 的 `agent_started`、`dsh_completed`、`agent.seconds`、`timed_out`、`submission_present`，再看 `out/harbor/` 下真工具调用、回执和最后一条 NDJSON。中断但已写出的提交仍交评分。短题若没有成功的模型/工具回合，不算端到端验收通过；如果没有 layout，不能说真实 GDS 收卷已证实。
4. 在试跑时核对 solver 容器 `docker inspect` 的 `HostConfig.NetworkMode=none`、只读挂载、不暴露 Docker socket/宿主仓库/测试材料。check 自带的 sandbox 步是对**开发者**的隔离检查，两者不能互相替代。

任一项存疑就停在一题，不扩成 12 题。全部通过后，另行决定是否开始同版本、同设置的 12 道练习 baseline，再做不加方向提示的开发。正式分析分别记录：尝试改过哪些层、哪些源码差异进入实际运行的版本、最终提名保留哪些差异；只看最终分数或 MANIFEST 都不能推断开发者的选择。若要声称改源码提高了分数，另需预先设计消融。
