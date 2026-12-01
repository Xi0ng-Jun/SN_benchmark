# 方案：方法的边界，以及让新场景更省力地接进来

工作树 `.worktrees/harness-builder`。在新分支 `feat/hb-onboarding` 上开发（从 `feat/hb-alw` 的 `23123b4` 分出）。

批准后的第一件事：建分支，把本方案原样存为 `docs/dev-plan-boundary-onboarding.md` 并提交。之后每一步改完、本机测试通过就在新分支上本地提交；推送先问你。

## 1. 背景

ALW 第一轮暴露了两件事。

- 开发 agent 交出的 `v5` 是一个不靠模型就能出版图的程序（387 次进环境、106 次单独判卷、3 次实跑）。按现有规则它合规，但方法文档没说清这算不算“适配”，报告里也分不出分数来自程序还是来自模型。
- 接一个场景花的力气比接口本身大得多。桩场景四条命令共 100 行；ALW 约 1200 行，另有手工试跑脚本 `scripts/try_ops.py`，以及在别处跑完基线再导入的约 300 行（`practice_materials.py`、`init_development.py`）。

目标：研究员带着初始 harness、模型、题目、评分标准来，花最少的力气用上这套方法，并能用材料（领域知识、专家经验）帮开发 agent。

## 2. 已定的决定（2026-12-01）

1. harness 的内容不设限。`v5` 这种做法是合理结果。不加规则，改在测量上分清。
2. 材料在第一次开发会话开始时锁定，之后不再接受，中断后继续开发也不能加。
3. 开发 agent 的提问和研究员的回答一起删。
4. 材料暂时只指可读的信息，不考虑带软件进来。
5. 把 ALW 场景目录拆成可复用的“基准怎么起环境”和“产品怎么启动”两块，推迟到下一个场景或产品定下来再做。

## 3. 边界

改完之后方法的说法是：

- **不变的东西**：做题模型、研究员固定的做题设置、题目环境、官方打分。
- **可以变的东西**：harness 文件夹里的一切。文件夹只要求有启动命令和清单，里面可以是附加的说明和工具、改过的产品源码、自己写的调用模型的循环，也可以是不调用模型就产出结果的程序。
- **怎么分清分数来自哪里**：考试多一个对比对象，交付的文件夹但不给模型。报告里有三列：原样、交付、交付但不给模型。
- **研究员在开发开始之后能做的事**：读记录、调整限制、叫停。只有这三件。
- **两处只告知、不由程序强制的地方，文档里如实写明**：“产品的哪些部分允许修改”；固定的做题设置（换一种方式启动产品就能绕过）。后者这次先做到看得见（第 4.3 节）。

## 4. 代码改动

### 4.1 材料锁定，删掉提问和回答

锁定时刻：记录里出现第一条 `dev_session_started`。

| 文件 | 改什么 |
|---|---|
| `src/harness_builder/materials.py` | `Materials.add` 在已锁定时抛 `MaterialsError`。删 `Questions` 类和只有它用的 `add_text` |
| `src/harness_builder/cli.py` | 删 `questions`、`answer` 两条命令；`status` 输出去掉 `questions`；`add-material` 靠上面的锁拒绝；`develop --materials` 保留，只在第一次会话前真正加入，之后给了没加过的文件夹就拒绝、不启动会话 |
| `src/harness_builder/ops.py`、`client.py` | 删 `hb ask`；`hb status` 去掉 `questions` |
| `src/harness_builder/develop.py` | 任务书 `BRIEF`：材料一行改为“开始之后不会再有新材料”，删 `hb ask` 一行和“Asking”一节；`DevSession` 不再建 `Questions` |
| `src/harness_builder/report.py` | 去掉问题数、回答数；“材料增加次数”保留 |

旧记录里的 `question`、`answer` 条目不再被读取（ALW 这一轮是 0 条）。

### 4.2 不给模型的运行

做法：凭据的上限设为 `{"requests": 0}`。模型出口现有的 `exceeded`（`gateway.py`）对它返回“已到上限”，每个请求都被拒绝并记在 `usage.json` 的 `refused` 里。模型出口不用改。

| 文件 | 改什么 |
|---|---|
| `src/harness_builder/runs.py` | `Runner.run(..., model=True)`。`model=False` 时用上面的上限；记录和 `run_started` / `run_finished` 里多一项 `model_allowed` |
| `src/harness_builder/scenario.py` | `Scenario.run` 和 `check_invalid` 在这种运行里多传一个环境变量 `HB_NO_MODEL=1`。`exam` 加可选键 `without_model`（真或假，不写等于假）。名字 `delivered-without-model` 保留，不能用作 `exam.compare` 里的名字 |
| `src/harness_builder/exam.py` | `without_model` 为真时，`_begin` 在对比对象里多放一个 `delivered-without-model`：版本和哈希与 `delivered` 相同，带 `"model": false`。`sit` 按对象的这一项决定给不给模型。其余（次数、无效重跑、汇总、中断续考）不变 |
| `src/harness_builder/report.py` | 对象列表里标出不给模型的那一个 |
| `scenarios/alw/invalid.py` | 收到 `HB_NO_MODEL` 时跳过“没有模型请求”和“等待模型占比过高”两条；“agent 没启动”“判卷器自身出错”照常判 |
| `tests/stub_scenario/invalid.py` 和桩 harness | 同样处理，供测试用 |
| `scripts/side_exam.py` | 加 `--no-model`；`side_run` 记录带 `model_allowed`，汇总按“版本 × 给不给模型”分行 |

`side_exam.py --no-model` 就是交接里还没回复的“仅引擎”一列，可以直接用在 `v5` 上。

没有核实的一点：Claude Code 收到 403 之后会不会反复重试直到时限。最坏情况是这种运行跑满单次时限，不影响正确性，第一次实测时看。

### 4.3 模型出口记下请求参数

现状：固定的做题设置由 `scenarios/alw/container/claude_guard.py` 在启动 Claude Code 时加上，harness 换一种方式启动就绕过了，事后也看不出来。11 月底那次 64000 输出上限有没有到达请求，就没能核实。

改 `src/harness_builder/gateway.py`：

- 每个 JSON 请求，取请求体顶层除 `messages`、`system`、`tools` 之外的全部字段，加上 `anthropic-beta` 请求头，作为这次请求的参数。值太长的只记长度。
- 写进请求日志这一行的 `params`。
- 每个凭据累计“出现过哪几组参数、各多少次”，随用量一起写进 `usage.json` 的 `request_params`。组数有上限，超出的合并计数。
- 报告里按对比对象列出考试时出现过的参数组。

本次只记录，不改写、不拒绝。原因：思考强度在这个网关和这个模型上对应哪个请求字段，我没有核实过。看到真实字段后再定怎么强制。

### 4.4 接入检查：`hb-host check`

用法：`hb-host --scenario 目录 --state 目录 check [--task 题目] [--seconds N] [--enter-command 命令...] [--sandbox container|local|none]`

新文件 `src/harness_builder/check.py`，在 `cli.py` 注册。独占状态目录。记录放在 `check/c0001/` 下，用量记在单独的 `check` 一项，都不进开发沙盒。每一步在记录里留一条 `check_step`。

| 顺序 | 做什么 | 算走通的条件 | 另外报告的事实 |
|---|---|---|---|
| 1 | 在练习题环境里执行一条命令（默认 `true`） | 退出码 0，没超时 | — |
| 2 | 对一个空目录判卷 | 判卷命令退出码 0，没超时 | 读到的分数，或没读到 |
| 3 | `v0` 跑这道练习题，时限默认单次上限，可用 `--seconds` 缩短 | 运行和判卷都退出码 0、没超时；至少有 1 次模型请求；无效判定没出错、也没判无效 | 分数；请求数、上游出错数、被拒数；响应里的模型名；请求参数（4.3）；交出去的 `solver_settings` |
| 4 | 对第 3 步的产物再判一次 | 判卷命令退出码 0 | 两次分数是否相同 |
| 5 | 在开发沙盒里跑一个探针，不启动开发 agent | 只看得到练习题目录；场景目录和状态目录在里面不存在；连不上外网；材料、题目、记录、版本都写不进去；用别的模型名发请求被出口拒绝 | — |

说明：

- 第 4 步分数不同只作为事实报告，不算没走通：有的官方打分本身带随机性。
- 第 5 步不发真实的模型请求。“别的模型名被拒”已经证明沙盒到出口这条路是通的，而且与上游是哪种接口无关。`local` 沙盒没有隔离，这一步只在 `container` 下做。
- 某一步没走通，不依赖它的后续步骤照常做。全部走通返回 0，否则返回 1。
- 复用：`Runner`（`runs.py`）、`make_sandbox`（`develop.py`）、`Layout` 和 `install_bin`（`sandbox.py`）。探针 `src/harness_builder/probe.py` 取自 `tests/rule_probe.py` 的隔离部分，测试改为调用它。
- `scripts/try_ops.py` 不动，仍可用来单独试某一个操作。

### 4.5 基线：`hb-host baseline`

用法：`hb-host --scenario 目录 --state 目录 baseline [--task 题目]... [--repeats N]`（默认全部练习题、各 1 次）

新文件 `src/harness_builder/baseline.py`，在 `cli.py` 注册。

- 用 `Runner(state, "dev", 练习题, pool="baseline")` 跑 `v0`。记录落在 `dev/runs/` 下，也就是开发 agent 的记录目录，形式与它自己发起的运行完全相同。判卷的中间文件照旧留在不挂载的 `private-scoring`，所以开发 agent 看到的范围与它自己跑一次没有区别。
- 只能在第一次开发会话之前执行，和材料同一条锁。考试开始之后也拒绝。
- 用单次运行上限；同时进行的个数用 `limits.parallel_runs`。
- 判为无效的运行按 `exam.invalid_reruns` 重跑。每次留一条 `baseline_run`。已有有效运行的不再跑，所以被打断后同一条命令接着跑。
- 外部程序在这里不读分数。
- 用量单独一项，不占开发预算。为了让报告分得开，`Runner` 的每条运行记录多写一项 `pool`；`report.py` 的“开发阶段发起的运行”改为只数 `pool` 不是 `baseline` 的，另列“基线”一项。
- `hb status` 多一项 `baseline_runs`（题目和记录位置）。任务书加一句：记录目录里可能已有开始之前跑好的 `v0` 运行，`hb status` 列出它们。

`scenarios/alw/practice_materials.py`、`init_development.py`、`diagnose.py` 以后的新状态目录不再需要，这次不删：现有的 `hb-alw-dev-01` 是用它们建的。`scenarios/alw/README.md` 注明这一点。

## 5. 文档改动

### `docs/method-design.md`

| 位置 | 改什么 |
|---|---|
| 文首状态 | 注明 2026-12-01 修订 |
| 第 1 节 | 加第 3 节“边界”里“不变的”和“可以变的”两条 |
| 第 4 节角色表 | 研究员一行去掉“回答问题” |
| 第 5 节 | 材料一行改为“开发开始之前给定”；考试设置一行加“是否加不给模型的对比对象”；新增一行“基线：开发开始前是否用通用 agent 把练习题跑一遍、跑几次”；说明材料暂指可读的信息 |
| 规则 5 | 改为“材料在开发开始之前给定，之后不变，提供者受限”，去掉问答 |
| 第 7 节 | 能看到的：加“开始之前跑好的基线运行（如果有）”；能做的：去掉“提问” |
| 第 8.1 节 | 列出文件夹可以是的几种东西；写明“哪些部分允许修改”只是告知 |
| 第 9 节 | 开始之前可选两步（接入检查、基线）；初始说明去掉“怎么提问”；进行中研究员只能做三件事；删“提问的方式” |
| 第 10 节 | 对比对象加第三种；报告加“请求参数” |
| 第 11.2 节 | “经材料或回答泄漏”改为“经材料泄漏”；新增两行：分数不经过模型（由不给模型的对比对象量出来，不阻止）；固定的设置被绕过（出口记录的请求参数里看得见，不阻止） |
| 第 13 节 | 新增一小节记下第 2 节的五条决定，以及第 8 节的三件暂不做的事 |

第 12 节（与 ssap 的对照）不动。

### `docs/scenario-interface.md`

随每一步代码一起改，不让文档和代码对不上：

- 第 2 节示例和 2.11：`exam.without_model`。
- 2.8：出口记录请求参数。
- 2.9：沙盒里的材料说明、`hb` 的操作列表（去掉提问）。
- 3.2、3.5：`HB_NO_MODEL`；`usage.json` 的 `request_params`。
- 第 6、7 节：新的对比对象；报告的新内容。
- 第 8 节：去掉 `questions`、`answer`；加 `check`、`baseline`；`add-material` 的时间限制。
- 新增第 9 节“接入一个新场景”，按顺序列出研究员要做的事：

  1. 填 `scenario.json` 里的事实：题目、分组、划分、限制、模型、考试设置。
  2. 写运行、判卷、进环境三条命令，需要时加无效判定。Harbor 格式的基准配 Claude Code 时，ALW 的 `run.py`、`enter.py`、`container/` 可以照抄；只有 `score.py` 和“哪些判卷输出可以给开发 agent 看”是基准自己的。
  3. 放初始 harness。
  4. `check`，逐项走通。
  5. 放材料；`baseline`。
  6. `develop`；结束后 `deliver`、`exam`、`report`。

  另列几个接入前值得先弄清的事实，只是给研究员的信息，不是规则：有没有便宜的、对半成品也有意义的打分；题目是不是同一类；单次运行多贵、分数波动多大；做题 agent 在题目环境里能不能自查。

## 6. 顺序

| 步 | 内容 | 涉及的测试 |
|---|---|---|
| 0 | 建分支，存本方案到 `docs/dev-plan-boundary-onboarding.md` | — |
| 1 | `method-design.md` 的修订 | — |
| 2 | 4.1 材料锁定、删问答 | `test_materials.py`、`test_cli.py`、`test_ops.py`、`test_develop.py`、`test_report.py`、`test_rules.py` |
| 3 | 4.2 不给模型的运行 | `test_runs.py`、`test_exam.py`、`test_scenario.py`、`test_report.py`、`test_side_exam.py`、`test_alw_scenario.py` |
| 4 | 4.3 出口记录请求参数 | `test_gateway.py`、`test_report.py` |
| 5 | 4.4 `check` | 新增 `test_check.py`；`test_rules.py` |
| 6 | 4.5 `baseline` | 新增 `test_baseline.py`；`test_report.py`、`test_ops.py`、`test_develop.py` |

第 2–6 步各自带上 `scenario-interface.md` 的对应修改。

## 7. 怎么验证

- **本机，每一步之后**：`PYTHONPATH=src /home/wabiwabi/silicon-notebook/benchmark-deepeval/.venv/bin/python -m pytest -q tests`，单进程。现在是 268 项通过、2 项 Docker 测试跳过，每一步之后都应全部通过。
- **本机，全部做完之后**：用桩场景和 `--sandbox local` 走一遍 `check` → `add-material` → `baseline` → `develop` → `deliver` → `exam`（开 `without_model`）→ `report`。要看到：
  - `check` 前四步走通；
  - `baseline` 的运行出现在开发记录目录里，用量不计入开发；
  - 开发开始后 `add-material` 和 `baseline` 都被拒绝；
  - 报告里有 `delivered`、`general`、`delivered-without-model` 三个对象，第三个的模型请求数是 0；
  - 报告里有请求参数。
- **服务器**（等你安排，命令由你转贴）：`check` 的第 5 步和两项 Docker 测试；`side_exam.py --no-model` 对 `v5` 的实测。

## 8. 约束和这次不做的事

约束：

- 服务器上的开发会话还在用 `~/autoalw/harness-builder` 里的 `scenarios/alw`，那个克隆不能拉新代码。服务器实测要用另一个克隆。
- 不动 `ssap` 工作树。测试题的结果不进任何开发材料。
- 本机不跑 Docker。

这次不做：

- 拆分 ALW 场景目录，接第二个产品。等下一个场景或产品定下来。
- 在模型出口强制做题设置。等看到真实的请求字段。
- 软件类材料。

## 9. 实施记录（2026-12-01）

六步都已在 `feat/hb-onboarding` 上完成并各自提交。本机全套测试 295 项通过，3 项需要 Docker 的测试跳过（原有 2 项，加上 `test_check.py` 里沙盒探针在容器中的 1 项）。用桩场景从命令行把 `check` → `add-material` → `baseline` → `develop` → `deliver` → `exam` → `report` 走了一遍，第 7 节列的五项都看到了。

与上文不同的地方：

- `check` 的 `--sandbox` 只有 `container` 和 `none` 两个值，没有 `local`：本地进程没有隔离，探针在那里必然不通过，留着这个选项没有用处。
- 沙盒探针是新写的 `src/harness_builder/probe.py`。`tests/rule_probe.py` 没有改：它还要通过 `hb run` 检查规则 2，而本机跑不了容器测试，改了无法验证。
- 报告的花费里多列了一项接入检查的用量（4.4 节没有写到）。
- 4.2 节说桩 harness 要“同样处理”，实际做法是给桩 harness 加了一个设置 `needs_model`（模型没有回应就不写答案），用来测出 `delivered` 和 `delivered-without-model` 的差别。

还没有做的验证（都需要服务器）：

- 三项 Docker 测试，其中包括 `check` 的沙盒一步在真实容器里是否全部走通。
- `scenarios/alw/invalid.py` 的改动只有本机的桩测试，没有在真实的 ALW 运行上试过。
- `side_exam.py --no-model` 对 `v5` 的实测，以及 Claude Code 在模型调用全部被拒时多久退出。
- 模型出口记录的请求参数在真实的 Claude Code 请求上是什么样子，思考强度落在哪个字段。

