# ALW DSH headless 路由

**已验收的是客户端发出的请求，不是真模型推理。** 详见 [本机实测 JSON](probe-result.json)。一台机器上的 npm 安装版 `@deepseek-ai/dsh@0.2.2-rc.3`、Node v24.20.0、临时 HOME/cwd、随机假凭据、本地 `127.0.0.1` SSE 假上游。未访问真实模型；未修改全局 profile。

## 容器调用

在已隔离、只向受控网关放行网络的题目容器中，调用方设置 `HB_MODEL_URL`（网关 HTTP(S) origin，不带 path）、`HB_MODEL_KEY`（本次运行的网关 token）、`HB_MODEL`、`HB_SETTING_REASONING_EFFORT=max`，然后运行：

```sh
python3 /path/to/launch.py < task.txt > events.jsonl 2> diagnostics.log
```

`launch.py` 保留 cwd 和标准流，用新的私有 `$TMPDIR/alw-dsh-*/`（未设 TMPDIR 时为系统临时目录）作为 DSH_HOME。它用 `execve` 直接切换到固定 `/opt/hb-dsh/bin/dsh-from-snapshot headless --patch ... --json --permission-mode danger-full-access --approval-policy never -`，生产 CLI 没有 PATH 查找、命令覆写或 npm 回退。只在 Python 测试中允许为 `launch(product=...)` 传入绝对路径。拒绝非 max、缺少必填值及未知 `HB_SETTING_*`。成功必须同时看产品退出码和最终 NDJSON 的 `final.reason.kind == "completed"`；工具调用本身的业务成功应另行检查。

临时 overlay 路由 `deepseek-official` → `@deepseek-ai/dsh-llm-deepseek-api-key` → `POST $HB_MODEL_URL/v1/messages`，使用 `x-api-key`、原始 `HB_MODEL` 和 `output_config.effort=max`。秘钥只通过变量名 `HB_MODEL_KEY` 引用，不写入配置或命令行。不给 solver 另加输出 cap；这不等于 wire 不含 `max_tokens`，实测产品默认是 256000。此处是 DeepSeek 的 Messages 兼容协议（`thinking.type=enabled`，无 `budget_tokens`），不是对任意 Anthropic 服务的兼容性承诺。

未额外配置时，实测第三个请求是首题标题生成：`thinking.type=disabled`，`max_tokens=4096`，无 `output_config.effort`；另外，原生适配器还会把 `dsh_session_log` 和 `dsh_plugin_packages` 附入模型请求。为使验收请求均为 max 且不把整段会话日志/插件清单作为自定义字段交给网关，只在本次 overlay 禁用 `session-title-llm`、`session-log-deepseek` 和 `plugin-package-inventory-deepseek`。原生解题 agent、工具执行与本地会话持久化保留。不要把这次测量解释为额外子代理、压缩等所有未来调用都已覆盖；正式运行应核对网关实际 `request_params` 和模型记录，若不符，整次不算有效对照，不下调 effort 重试。

## 复验

```sh
# 从仓库根目录；不依赖 Harbor、题库或真实凭据
python3 -B experiments/alw-dsh/route/probe.py --product "$(command -v dsh)"
# 已装快照的目标环境；不用 --product 就检查固定快照入口
PYTHONPATH=src python3 -B experiments/alw-dsh/route/probe.py --harness /path/to/harness --hb-gateway
```

[probe.py](probe.py) 不继承操作者的环境或真实 key，创建空 HOME 和工作目录。伪上游先返回唯一的只读 `read(probe.txt)` 指令，再检查实际工具结果中有仅存在于工作文件的随机串，最后返回固定答案。输出仅保留脱敏请求摘要、日志事件名和断言。临时 probe 环境退出后自动回收。

- 两次请求都命中 `/v1/messages`、认证匹配、`model=deepseek-v4-1-flash`、`stream=true`、`thinking={"type":"enabled"}`、`output_config={"effort":"max"}`、`max_tokens=256000`。不再有额外标题调用或 DSH 专用字段。
- 两步均有 24 个工具声明（包括 `bash`、`write`、`read`）；仅 `read` 实际执行过。stdout 包含 `tool_call`、`tool_result`、`final`，非空本地会话日志已生成；stderr 空，进程返回 0。未逐条解压验证磁盘日志，未测试 Bash/EDA 工具或 ALW 答题。
- 生产运行的 DSH_HOME 在 disposable 容器内保留；需要持久化 stdout/stderr 应由调用方重定向并限制访问。进程工具和本地日志可以接触题面/文件/环境变量，不应向容器注入真实上游秘钥；仅注入限额的网关 token。`danger-full-access` 不是安全沙箱，隔离及出口约束由外层容器负责。
- 本机 npm 实测不证明服务器源码快照、网关、实际模型、额外工具或 benchmark 均可工作；需对目标快照再跑本 probe，并对真实受控网关做单题准入。若拒绝 256000 或上述 Messages 字段，应单独报告；不应静默更换协议、模型、cap 或 effort。

来源（该安装版内）：`docs/user/index.md`、`@deepseek-ai/dsh-headless/README.md`（stdin、`--json`、终态和授权）、`@deepseek-ai/dsh-agent-default-model/README.md`（会话默认）、`@deepseek-ai/dsh-llm-deepseek-api-key/README.md`（凭据和 endpoint）、`@deepseek-ai/dsh-llm-deepseek/src/serialize.ts`（wire 参数）、`@deepseek-ai/dsh-session-persistence-jsonl/README.md`（按会话落盘）。
