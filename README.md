# O2D workflow

Codex 拆解需求、写任务说明、审查代码和验收。执行器从标准输入接收方案，通过本机 DSH Headless 调用一个编码模型。部署、推送和审批由监督者管理。

| 参数 | 请求模型 | 固定思考档位 | 服务与 DSH 托管凭据 |
| --- | --- | --- | --- |
| ds | deepseek-flash | max | api.deepseek.com，DEEPSEEK_API_KEY |
| sol | gpt-6.2-sol | xhigh | www.cctq.ai/v1，CCTQ_API_KEY |
| astra | gpt-6.3-astra | high | www.cctq.ai/v1，CCTQ_API_KEY |

## 运行

使用 Linux、Python 3.12 标准库和已构建的 DSH 0.3.0-rc.2。默认上级目录为 DSH 根目录，可用 `DSH_ROOT` 指定其他源码目录。用 `O2D_NODE` 指定 Node 可执行文件，默认优先用 NVM 的 24.22.3，再查 PATH。使用 DSH 的托管凭据和现有 Headless 配置，调用时叠加临时配置。请先确认工作目录及本机配置可信，并在 DSH 配好表中的凭据。

在本仓库执行以下命令。任务说明应明确允许修改的文件、完成条件和要运行的测试。复审后用同一模型、目录和返回的 session 续跑。

```bash
python3 worker.py ds --cwd /path/to/workspace < plan.md
python3 worker.py ds --cwd /path/to/workspace --resume "$SESSION_ID" < review.md
```

每轮默认限时 600 秒，可用 `--timeout` 调整。DSH 使用 workspace-write 和 never，需人工审批的工具操作会被拒绝。超时后执行器终止本次进程组。失败时检查标准错误提示的运行目录、stderr.log 和已产生的变更。返回 JSON 中 completed 要求正常退出、会话匹配、终态 completed 且 DSH v4 请求记录中的模型和档位通过检查。工具或测试仍可能失败，监督者需要检查实际文件和测试退出码。

## 验证

```bash
python3 -m unittest -v
python3 phase1.py
python3 compare.py
```

第一条仅运行离线测试。后两条调用真实模型，可能产生费用。phase1.py 给 DeepSeek 下发区间合并任务，然后在原会话增加逆序校验，检查代码和测试都有变更。审阅生成文件后，在输出目录复跑 `python3 -B -m unittest` 并检查逆序输入触发 ValueError。

compare.py 顺序给三个模型下发同一份 [task.md](task.md)，每个模型使用独立空目录。可用 `--route sol` 等参数单独运行。审阅生成的代码之后，在隔离环境中对打印的批次目录下的 ds、sol、astra 分别执行验收。grade.py 会执行生成的 Python 代码，Python 隔离模式本身不提供安全沙箱。

```bash
timeout 10 python3 -I -B grade.py "$BATCH/ds"
```

见[首轮结果](RESULTS.md)。模型请求会发送任务、DSH 上下文和工具读取的内容到所选服务。只在允许发送的项目运行。会话、工具输入输出和任务结果保存在本机 `~/.local/state/o2d/`，可能包含源代码和敏感信息。停止任务后可按需移除对应目录，删除会话记录会导致无法续跑。DSH 自身的缓存和配置独立管理。
