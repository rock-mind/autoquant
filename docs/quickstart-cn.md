# AutoQuant 快速上手指南

## 安装

```bash
git clone https://github.com/rock-mind/autoquant.git
cd autoquant
uv sync
```

> 需要 Python 3.10 或更高版本。推荐使用 [uv](https://github.com/astral-sh/uv) 管理依赖。

---

## 数据源

AutoQuant 支持三个 A 股数据源，按优先级排列：

| 数据源 | 费用 | 说明 |
|--------|------|------|
| **AKShare** | 免费 | 默认主数据源，无需配置，直接可用 |
| **BaoStock** | 免费 | 备用数据源，无需配置，自动登录/登出 |
| **Tushare** | 免费额度 + Token | 可选。需要注册账号获取 Token |

### 配置 Tushare（可选）

如果你有 Tushare 账号，设置环境变量即可启用：

```bash
export TUSHARE_TOKEN="你的token"
```

不设置此变量时，系统会自动跳过 Tushare，使用 AKShare 和 BaoStock。

---

## 预下载数据

首次使用前，建议预先下载股票数据到本地缓存。这样后续回测不需要等待网络请求：

```bash
# 下载前 500 只股票的日线数据（推荐）
uv run cache_all.py --limit 500

# 下载全部 A 股数据（耗时较长）
uv run cache_all.py
```

数据缓存在 `data/` 目录下，格式为 Parquet。默认下载 2018-01-01 至今的日线数据。

可以通过参数自定义日期范围：

```bash
uv run cache_all.py --start 2020-01-01 --end 2025-12-31 --limit 500
```

---

## 运行回测

确认数据已缓存后，运行一次回测：

```bash
uv run backtest.py
```

回测会输出以下信息：

- 训练集得分（score）
- 验证集得分（score_val）
- 五项指标明细：Sharpe、最大回撤、年化收益、胜率、盈亏比

---

## 使用 AI Agent 自动优化

AutoQuant 的核心理念是让 AI Agent 自主迭代优化策略。推荐使用 [Claude Code](https://claude.com/claude-code)：

1. 在 Claude Code 中打开项目目录：

```bash
cd autoquant
claude
```

2. 让 Agent 按照 `program.md` 执行优化循环：

> 请按照 program.md 的指令执行自动优化循环。

Agent 会自动完成以下工作：

- 创建实验分支
- 修改 `strategy.py` 中的策略逻辑
- 运行回测并提取分数
- 得分提升则提交（keep），下降则回退（drop）
- 将每次实验记录到 `results.tsv`
- 循环迭代直到收敛或达到上限

### 控制股票池大小

通过环境变量控制回测使用的股票数量：

```bash
# 默认 500 只
export AUTOQUANT_STOCK_POOL=500

# 快速测试用 100 只
export AUTOQUANT_STOCK_POOL=100
```

---

## 查看结果

### 实验历史

所有实验记录保存在 `results.tsv` 中，包含以下字段：

| 字段 | 说明 |
|------|------|
| commit | Git commit hash |
| score | 训练集综合得分 |
| score_val | 验证集综合得分（决策依据） |
| status | keep / drop / crash |
| description | 本次修改的描述 |
| timestamp | 时间戳 |

可以用任何支持 TSV 的工具查看：

```bash
# 终端查看
column -t -s $'\t' results.tsv

# 或用 Python
import pandas as pd
df = pd.read_csv("results.tsv", sep="\t")
print(df.tail(20))
```

### 可视化分析

项目提供 `analysis.ipynb` 用于可视化实验结果，包括：

- 得分随迭代次数的变化趋势
- 各指标的分布和相关性
- 策略收益曲线

```bash
uv run jupyter lab analysis.ipynb
```

### Git 历史

每次 keep 的策略都对应一个 git commit，可以通过 git 历史回溯任意版本：

```bash
git log --oneline
git diff HEAD~5 strategy.py
```
