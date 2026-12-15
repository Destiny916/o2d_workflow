用 Python 3 标准库实现 scheduler.py 的 schedule(jobs, workers)，只在当前目录创建这个文件和 test_scheduler.py。写 unittest 并执行 python3 -m unittest -v。禁止联网、Git、子代理及读取目录外的项目文件。最后简报测试结果。

jobs 是字典列表，每项有唯一非空字符串 id，正整数 duration，可选整数 priority 默认 0，可选字符串列表 deps 默认 []，重复依赖视为一次。workers 为正整数。布尔值不算整数。对非法类型、缺失必填项、重复 id、未知依赖、自依赖、循环依赖均抛 ValueError。不得修改输入。

输出按实际分派顺序的 (id, start, end) 元组列表。从时刻 0 开始，所有依赖完成后才就绪。每个时刻先释放所有已完成的任务，再在全部就绪任务中按 priority 从大到小、同优先级按 id 字典序从小到大填满空闲 worker。不可抢占，不可按时间单位逐步模拟。要求大图也能工作，目标 O((V+E) log V)。
