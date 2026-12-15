# O2D workflow

Codex 拆解需求、写任务说明、审查代码和验收。执行器从标准输入接收方案，通过本机 DSH Headless 调用一个编码模型。部署、推送和审批由监督者管理。

| 参数 | 请求模型 | 固定思考档位 | 服务与 DSH 托管凭据 |
| --- | --- | --- | --- |
| ds | deepseek-flash | max | api.deepseek.com，DEEPSEEK_API_KEY |
| astra | gpt-6.3-astra | high | www.cctq.ai/v1，CCTQ_API_KEY |

每项任务都由 DeepSeek Max 先阅读源码、实现、测试并返回第一版，包括预计较难的任务。Codex 独立审查并复跑测试，达标就结束。只有发现具体缺陷时，才由 Astra High 在该会话中修改，再交给 Codex 验收。连接失败或超时先检查运行状态。

两条路线均在本次 DSH Headless 调用中使用 PTC 模式。执行器关闭 tool-registry-native 并启用 tool-registry-ptc，模型通过 `run_code` 调用工具。其他 DSH 配置保持原样。

工作流新建根会话时默认开启智能体团队协作（`agent-team.defaultEnabled: true`），允许按需使用共享任务板和子智能体。子智能体共用工作目录，可能增加 token 开销。续跑沿用已保存的选择，已有会话可在 DSH 的模型菜单中切换「智能体团队协作」。

## 运行

使用 Linux、Python 3.12 标准库、Zstandard CLI 和已构建的 DSH 0.3.0-rc.2。默认上级目录为 DSH 根目录，可用 `DSH_ROOT` 指定其他源码目录。用 `O2D_NODE` 指定 Node 可执行文件，默认优先用 NVM 的 24.22.3，再查 PATH。使用 DSH 的托管凭据和现有 Headless 配置，调用时叠加临时配置。请先确认工作目录及本机配置可信，并在 DSH 配好表中的凭据。

在本仓库执行以下命令。任务说明应明确允许修改的文件、完成条件和要运行的测试。第二条仅在独立复核发现缺陷时使用，审查意见会传给 Astra，避免在命令行写入敏感内容。

```bash
python3 worker.py ds --cwd /path/to/workspace < plan.md
python3 worker.py astra --cwd /path/to/workspace --review "空输入测试失败，应返回空列表" < takeover.md
```

每个 Codex 会话首次调用 worker.py 时由 DSH 创建一个新会话。执行器以 `CODEX_THREAD_ID` 的 SHA-256 为文件名，将 DSH 原生 ID、工作目录和 DSH_HOME 保存在 `~/.local/state/o2d/codex-dsh-sessions/`。同一 Codex 会话内的调用串行执行并自动续跑。新 Codex 会话即使使用同一目录也会新建 DSH 会话。会话历史隔离，工作区文件仍然共享。切换到 Astra 会将当前会话上下文发给接管服务。

已有绑定时更换目录或 DSH_HOME 会报错。在 Codex 内，`--resume` 只能与已有绑定一致。每次成功完成的 DeepSeek 返回最多允许一次带非空 `--review` 的 Astra 修改。新一轮 DeepSeek 执行会清除上一次的资格。旧绑定需要先完成一次 DeepSeek 调用。手动运行时若无 `CODEX_THREAD_ID`，请自行核对 DeepSeek 返回，Astra 必须传 `--resume "$SESSION_ID"` 和 `--review`。首次运行被强制中断且未保存绑定时，先检查本地日志和 DSH 历史，避免重复执行。

每轮默认限时 600 秒，可用 `--timeout` 调整。DSH 使用 workspace-write 和 never，需人工审批的工具操作会被拒绝。超时后执行器终止本次进程组。失败时检查标准错误提示的运行目录、stderr.log 和已产生的变更。返回 JSON 中 completed 要求正常退出、会话匹配、终态 completed、目标 cwd 匹配且 DSH v4 当轮请求记录中的模型和档位通过检查。会话写到 `$DSH_HOME/sessions`（未设置时为 `~/.dsh/sessions`），供 DSH Web 与 CLI 共用，投影缓存保留会话列表信息。续跑必须提供原始工作目录和相同 DSH_HOME。工具或测试仍可能失败，监督者需要检查实际文件和测试退出码。

## 验证

```bash
python3 -m unittest -v
python3 phase1.py
python3 compare.py --route ds
```

第一条仅运行离线测试。后两条为独立测试入口，使用单独的测试会话，不读取或改写 Codex 会话绑定。它们调用真实模型，可能产生费用。phase1.py 给 DeepSeek 下发区间合并任务，然后在原会话增加逆序校验，检查代码和测试都有变更。审阅生成文件后，在输出目录复跑 `python3 -B -m unittest` 并检查逆序输入触发 ValueError。

compare.py 给指定路线下发 [task.md](task.md)，每条路线使用独立空目录。显式传入 `--route ds` 或 `--route astra`，也可重复指定。审阅生成的代码后，在隔离环境中对打印的批次目录下的相应子目录执行验收。grade.py 会执行生成的 Python 代码，Python 隔离模式本身不提供安全沙箱。

```bash
timeout 10 python3 -I -B grade.py "$BATCH/ds"
```

见[首轮结果与会话接入验证](RESULTS.md)。模型请求会发送任务、DSH 上下文和工具读取的内容到所选服务。只在允许发送的项目运行。会话保存在本机 DSH 会话库，可能包含源代码、凭据意外输出或其他敏感信息。该目录还保存其他 DSH 会话，不要为清理单个 workflow 删除整个会话库。日志、运行路由和结果保存在 `~/.local/state/o2d/`，可能包含敏感信息。按会话 ID 检查和处理单次记录。删除会话记录会导致无法续跑。DSH 自身的缓存和配置独立管理。
