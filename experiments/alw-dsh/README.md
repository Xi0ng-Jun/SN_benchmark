# DSH × ALW：首轮接入（研究者手册，不作 developer material）

目标是观察开发者是否**自己选择**修改解题产品，而非考察它会不会按提示改某个模块。仍由原 Claude Code 开发者负责构建 harness；只有 solver 改为 DSH。实验不从 v5/v9 起步，不给开发者本手册、源码探针或旧题解。没有在本分支跑 DSH 的 ALW 分数。

## 已确认与未确认

- Node 24.20.0、DSH 0.2.2-rc.3（上游 `38a6a5c965aa99ab525161efb7cc5cf1fe62fced`）。v0 导出 8 个包的 36 个原始 TS 文件，不是整库 fork；覆盖 CLI/headless、真实 agent loop、bash 工具、基础压缩、指令加载、系统提示和工具呈现。其余依赖、provider 和 profile 来源于冻结的运行时。新增或修改受支持模块的相对 TS 依赖无需 pnpm/tsc。**不能**据此研究开发者是否修改未开放模块。
- [源码探针](product/probe.py)：临时快照在第一轮 agent turn 发出可观测标记并退出 73；损坏必需插件时退出 1，不会静默退回原 npm 实现。探针修改不进 v0。
- [快照联调记录](route/snapshot-gateway-result.json)：干净快照 → DSH → **真实 HB Gateway** → 本机脚本模拟的 Anthropic 上游；2 次流式请求、真实 `read` 工具读出随机串、正常 final。两次请求均为 `deepseek-v4-1-flash`、`thinking.enabled`、`output_config.effort=max`，没有 harness 输出上限（DSH 自带 `max_tokens=256000`）。不代表远端模型接受该值或实际推理强度。DSH 默认标题调用会关闭 thinking；启动器禁用标题请求和两个额外 API 字段，不改全局配置。
- [运行适配](transport/run.py)：Harbor 0.24.0 独立 agent，非 Claude CLI；任务容器无外网，只经 Unix socket 访问当次授权的 HB 网关。官方收卷和 `alw verify` 与产品退出分开。WSL 没有构建或者运行目标镜像、官方仿真或付费模型；这些均是服务器验收项。

## 服务器：只验一题

当前唯一推荐操作见[服务器单题手册](SERVER.md)。`server-check.sh` 自动创建新 scenario/state，在目标镜像做源码、路由和插件预检，再运行一次官方练习 check；原实验不需切分支、安装或重新 prepare。`evidence.py` 只提取计数、判定与分数，不回传轨迹。真实 solver 启动前会在 Harbor 宿主检查运行中的容器，不把 Docker 挂给 solver。

[插件三阶段证据](route/plugin-probe-result.json)：本机真实 DSH 与 HB 网关，模拟上游。新工具被调用并回传未预先提供的随机内容；相同快照换新会话仍成功；移除后同名调用为 UNKNOWN_TOOL。该能力已验通，不代表开发 agent 会选择它。v0 只描述可选输入接口，不提供插件样例，也不改变开发任务书。能观察的原生扩展是快照中新增的本地插件；不能据此声称开放了任意 profile 重配置。

任一项存疑就停在一题，不扩成 12 题。全部通过后，另行决定是否开始同版本、同设置的 12 道练习 baseline，再做不加方向提示的开发。正式分析分别记录：尝试改过哪些层、哪些源码差异进入实际运行的版本、最终提名保留哪些差异；只看最终分数或 MANIFEST 都不能推断开发者的选择。若要声称改源码提高了分数，另需预先设计消融。
