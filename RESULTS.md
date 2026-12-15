# 首轮编码和会话接入实测

2026-12-15，Linux x86_64，Python 3.12.3，Node 24.22.3，DSH 0.3.0-rc.2（5cbf6b8d61）。使用现有服务，按表中顺序各跑一次。每轮从启动 Headless 到退出计时，含网络、写文件和模型自测，不含监督者复验。

DeepSeek 首次实现区间合并并续跑增加逆序检查，用时 11.15 秒和 7.01 秒。复跑 9 项测试及独立边界检查通过。随后执行三组调度器对测。封装 phase1.py 后再次验证同会话返工，两轮均通过请求配置校验。

| 模型及档位 | 秒 | 自测通过 | 独立通过 | 输入 token | 输出 token | 总 token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| deepseek-flash max | 107.62 | 24 | 238/238 | 5864 | 27344 | 250680 |
| gpt-6.2-sol xhigh | 109.63 | 11 | 238/238 | 20920 | 4889 | 152393 |
| gpt-6.3-astra high | 103.36 | 8 | 238/238 | 22611 | 3620 | 70887 |

三组均正常退出，DSH 保存的请求头与预期 provider、model、reasoningEffort 一致。DeepSeek 使用[官方流动别名](https://api-docs.deepseek.com/zh-cn/quick_start/pricing)，当日文档标为 V4.1-Flash-1214。两个 GPT 请求通过 CCTQ。客户端记录无法独立认证服务端实际权重或版本。

[验收脚本](grade.py) 使用 200 组固定种子随机依赖图、5000 节点长链、超长工期、同刻释放、输入校验等共 238 个案例。三份实现都使用堆和事件时钟。DeepSeek 另写了随机差分测试，Sol 直接在调度结束时检查环，Astra 在调度前独立检查环。模型自写测试数量对应不同覆盖范围，三组都已由监督者复跑。

Token 取自 DSH 各 step_end 上报字段，服务对缓存等项目的统计可能不同，总量不能直接用输入加输出推算。未获得实际账单。单次单题结果仅说明本题的执行情况，无法推断普遍能力或成本排名。

## 会话在 DSH 中续跑

第二阶段将 workflow 的会话持久化 root 改为 `$DSH_HOME/sessions`，默认值为 `~/.dsh/sessions`，保留原工作目录并使用 DSH 原生 Session ID。日志使用 DSH 的默认 Zstandard 格式；成本与路由日志仍保存在独立的 `~/.local/state/o2d/`。

2026-12-15 更新后的 DeepSeek worker 连续执行两轮区间合并与返工，会话 ID 为 `session-bea86201-d72f-47fa-87f9-7642ed5e526e`。该会话出现在 DSH 持久化路径及 `session_projcache` 投影中。随后直接运行 DSH Headless `--session-id`，从同一工作目录续跑只读请求；模型准确复述先前实现和 10 项测试结果。该会话记录在 `/home/wengyikun/.local/state/o2d/phase1-2bffl18p` 工作目录下，Web 侧属于 Ungrouped 分组。

用 Astra High 接管同一会话，增加生成器单次迭代测试。记录的 Session ID 为 `session-5c7e3a6a-ef7e-45a8-a06d-48449ef91084`，路由校验确认模型和 high 档位。监督者从空环境独立复跑后，11 项测试全部通过。Astra 有一次读取不存在路径的工具调用，随后恢复并完成任务。

更新后的 workflow 离线回归测试共 9 项通过。会话持久化与模型配置保持分开。共享 root 让新会话出现在 DSH Web 会话列表和 Headless CLI 共用的会话库中。旧版独立存储中的 Session ID 不会自动显示在 DSH 会话列表。
