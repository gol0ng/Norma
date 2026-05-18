# Norma — 语义处理器 Agent

Norma 是一个基于 LangGraph 的**语义处理器 Agent**，通过 CLI 对外提供服务。支持任意兼容 Anthropic API 格式的 LLM（如 MiniMax、Claude 等）。

核心能力：7 个原子工具 + 动态技能系统（含 LLM 生成的 Python 自定义工具） + 多轮对话记忆 + 技能切换 + 心跳自动执行任务。

---

## 目录

- [安装](#安装)
- [配置](#配置)
- [CLI 命令详解](#cli-命令详解)
  - [norma run — 对话](#norma-run--对话)
  - [norma watch — 心跳监控](#norma-watch--心跳监控)
  - [norma skills — 技能管理](#norma-skills--技能管理)
  - [norma config — 配置管理](#norma-config--配置管理)
- [心跳任务详解](#心跳任务详解)
- [技能详解](#技能详解)
- [对话与记忆](#对话与记忆)
- [安全机制](#安全机制)
- [项目结构](#项目结构)
- [工作流程](#工作流程)
- [架构图](#架构图)

---

## 安装

```bash
git clone <repo-url>
cd Norma
pip install -e .
```

安装后即可使用 `norma` 命令（不需要 `python -m src.cli`）。

---

## 配置

在项目根目录创建 `norma.yaml`（复制模板后修改）：

```bash
cp norma.yaml.example norma.yaml
# 编辑 norma.yaml 填入 api_key
```

`norma.yaml` 示例内容：

```yaml
api_key: "your-anthropic-compatible-api-key"
base_url: "https://api.minimaxi.com/anthropic"   # 可选，默认使用 Anthropic 官方
model: "MiniMax-M2.7"                            # 主模型
classifier_model: "MiniMax-M2.7"                # 分类器模型（可用更小的）
tavily_api_key: ""                               # 可选，Tavily 搜索 key
workspace: "workspace"                          # 可选，workspace 目录（相对路径）
skills_dir: "skill_definitions"                   # 可选，技能目录（相对路径）
```

也可以不创建文件，直接用环境变量或交互式配置：

```bash
norma config setup
```

---

## CLI 命令详解

### `norma run` — 对话

```bash
norma run "消息内容"                       # 单次对话
norma run -s skillName "消息"              # 指定使用某个技能
norma run -c 会话ID "消息"                  # 指定会话线程（多轮对话）
norma run -w /path/to/dir "消息"           # 指定工作目录
```

| 选项 | 说明 |
|------|------|
| `-s`, `--skill` | 指定要激活的技能名称 |
| `-c`, `--conversation-id` | 会话线程 ID，相同 ID 共享对话历史，实现多轮对话 |
| `-w`, `--workspace` | 工作目录，所有文件操作限制在此目录内 |

**工作目录（`-w`）：**
- 不指定时，默认使用项目根目录下的 `workspace/` 文件夹
- 指定后，该目录成为文件访问的根目录（沙箱限制）
- checkpoint 也会保存在该目录的 `.norma_checkpoints/` 子目录下

**多轮对话示例：**

```bash
norma run -c dev "我叫小明，做智慧实验室管理系统"
norma run -c dev "我叫什么名字？"
norma run -c dev "我的项目是什么？"
```

三次使用同一 `-c dev`，对话历史会被记住。第三次问"我叫什么"时，agent 能正确回答"小明"。

**跨会话不共享记忆**：`norma run -c dev` 和 `norma run -c other` 是完全独立的两个对话线程，互不干扰。

---

### `norma watch` — 心跳监控

后台自动执行 `HEARTBEAT.md` 中的待处理任务，长运行进程，适合一直开着。

```bash
norma watch                             # 默认每 60 秒检查一次
norma watch --interval 30               # 每 30 秒检查一次
norma watch --heartbeat-file ./my.md    # 指定自定义任务文件
```

Ctrl+C 停止。

---

### `norma skills` — 技能管理

```bash
norma skills list                      # 列出所有已安装的技能
norma skills create "帮我创建一个数据可视化 skill"   # LLM 生成新技能
norma skills add ./code-reviewer.yaml   # 导入单个技能文件
norma skills add ./my-skill-dir/         # 导入整个技能目录（含 SKILL.md）
norma skills invoke code-reviewer "审查 src/ 目录"  # 调用指定技能
norma skills delete old-skill           # 删除技能
```

---

### `norma config` — 配置管理

```bash
norma config show                      # 查看当前配置（密钥已遮蔽）
norma config setup                       # 交互式配置向导
norma config set api_key "sk-..."        # 修改某项配置
norma config path                        # 显示配置文件路径
```

---

## 心跳任务详解

### 创建任务文件

复制 `HEARTBEAT.md.example` 作为模板：

```bash
cp HEARTBEAT.md.example HEARTBEAT.md
```

或在项目根目录手动创建：

```markdown
## 待执行

- [ ] TASK: 你的任务内容

## 执行中

## 已完成
```

### 启动心跳

```bash
norma watch --interval 60
```

每 60 秒检查一次 `HEARTBEAT.md`，发现 `- [ ] TASK:` 开头的行就会：

1. 将该行改为 `- [>] TASK: ...`（执行中标记）
2. 调用 agent 自动执行该任务
3. 执行完成后改为 `- [x] TASK: ...`（已完成标记）
4. 在任务下方追加执行结果（以 `<!-- result -->` 包裹）

### 多个任务

可以同时放入多个待执行任务：

```markdown
## 待执行

- [ ] TASK: 分析 src/ 目录的代码结构
- [ ] TASK: 生成项目 README

## 执行中

## 已完成
```

心跳线程会按顺序逐个执行，每个任务独立运行（使用不同的 conversation_id），互不干扰。

### 查看结果

执行完成后，`HEARTBEAT.md` 变为：

```markdown
## 待执行

## 执行中

## 已完成

- [x] TASK: 分析 src/ 目录的代码结构
<!-- result
src/ 目录包含以下模块...
-->
```

### 注意事项

- `norma watch` 必须在项目根目录（或包含 `HEARTBEAT.md` 的目录）运行
- 任务执行中（`[>]` 状态）时，心跳不会重复执行同一个任务
- 任务失败时标记为 `[x] TASK: ... [FAILED]`，附错误信息
- `HEARTBEAT.md` 不存在时静默跳过，不报错

---

## 技能详解

### 什么是技能

技能是一个 YAML 或 Markdown 文件，包含：

- **name** — 唯一标识名称（`lunwen`、`code-reviewer` 等）
- **description** — 简短描述，用于技能列表展示
- **tools** — 该技能可以使用的原子工具列表
- **instructions** — 系统提示词，激活技能时注入 agent 的上下文
- **code** —（可选）自定义 Python 工具函数，通过沙箱安全执行

### 内置技能

| 技能 | 说明 |
|------|------|
| `lunwen` | 中文毕业论文全流程（资料收集 → 结构设计 → 正文写作 → Word 成稿） |
| `nature-figure` | 科研图表生成（matplotlib / ggplot2） |
| `code-reviewer` | 代码审查（Bug、风格、安全、最佳实践） |
| `data-analyzer` | CSV/JSON 数据统计分析 |
| `research-assistant` | 网络研究 + 结构化报告 |
| `text-summarizer` | 文本摘要生成 |
| `nature-*` 系列 | 学术写作全家桶（润色、查重、引文、PPT 等） |

### 技能文件格式

**YAML 格式（`my-skill.yaml`）：**

```yaml
name: my-skill
description: 一个简短的描述
version: "1.0.0"
tools:
  - read_file
  - write_file
instructions: |
  你是 my-skill 技能。激活后：
  1. 先读取用户指定的文件
  2. 分析内容
  3. 返回结构化结果
```

**Markdown 格式（`my-skill/SKILL.md`）：**

```markdown
---
name: my-skill
description: 一个简短的描述
version: "1.0.0"
tools:
  - read_file
  - write_file
---

# My Skill

你是 my-skill 技能。激活后...
```

### 技能切换

在对话中 agent 可以主动切换技能，输出标记：

```
[SWITCH_SKILL: lunwen]
```

这会使 `load_skill` 节点重新加载目标技能的工具和指令，并继续执行后续任务。

---

## 对话与记忆

### 多轮对话原理

每次 `norma run -c <id>` 都会将对话历史（checkpoint）持久化到 `workspace/.norma_checkpoints/<id>.json`。

下次运行时带上同一个 ID，LangGraph 会自动从 checkpoint 恢复对话历史，继续上下文。

### 清理会话

删除 checkpoint 文件即可清除对话历史：

```bash
rm workspace/.norma_checkpoints/<id>.json
```

或启动一个全新的会话：

```bash
norma run -c new-session "你好"
```

### 技能栈

每次切换技能时，当前技能名称会被记录到 `skill_stack` 中，agent 可以知道"之前用过哪些技能"，避免重复切换。

---

## 安全机制

### 文件路径沙箱

所有文件操作（`read_file`、`write_file`、`delete_file`、`list_directory`）限制在工作目录（`workspace/` 或 `-w` 指定目录）内，禁止访问外部文件。

路径穿越攻击（如 `../../etc/passwd`）会被直接拒绝，返回错误字符串，由 agent 继续处理，不会崩溃。

### Shell 命令沙箱

`execute_shell` 使用 `subprocess.run(shell=False)` 执行，禁用管道、heredoc、shell 重定向。危险命令（如 `rm -rf /`）被拦截并拒绝。

### 技能代码沙箱

技能中 `code:` 字段的 Python 代码通过 AST 遍历安全校验：

- 禁止 `import os`、`import subprocess`、`import sys` 等危险模块
- 禁止 `eval()`、`exec()`、`compile()`、`__import__()` 调用
- 执行时使用受限 builtins（不含 `eval`、`exec`、`open` 等）
- 动态工具注册时使用命名空间前缀隔离（`skill.<name>.<tool>`）

---

## 项目结构

```
Norma/
├── norma.yaml                  # 用户配置（含 API key，gitignore）
├── norma.yaml.example          # 配置模板
├── HEARTBEAT.md.example        # 心跳任务模板
├── pyproject.toml              # 包定义，入口点：norma = src.cli:cli
├── requirements.txt             # 依赖
├── architecture.html           # 系统架构图（浏览器打开查看）
├── README.md                   # 本文档
├── workspace/                  # 默认工作目录（gitignore）
│   └── .norma_checkpoints/     # 多轮对话持久化文件
├── skill_definitions/           # 技能数据仓库
│   ├── code-reviewer.yaml
│   ├── data-analyzer.yaml
│   ├── lunwen/                 # 目录型技能（含 SKILL.md）
│   ├── nature-figure/         # 同上
│   └── ...
└── src/
    ├── config.py               # YAML 配置读取
    ├── state.py                # SemanticState TypedDict
    ├── cli.py                  # Click CLI（run / watch / skills / config）
    ├── checkpoint.py           # FileCheckpointSaver（JSON 持久化）
    ├── heartbeat.py            # Heartbeater 心跳引擎
    ├── tools/
    │   ├── atomic.py           # 7 个 @tool 原子工具
    │   └── registry.py         # 动态工具注册表
    ├── skills/
    │   ├── schema.py           # SkillDefinition Pydantic 模型
    │   ├── loader.py           # YAML/Markdown 解析
    │   ├── sandbox.py          # AST 安全校验 + 代码执行
    │   └── manager.py           # 技能 CRUD + load_skill_tools
    └── graph/
        ├── builder.py          # StateGraph 组装
        ├── nodes.py            # 7 个 node 函数（classify_intent / agent / ...）
        └── router.py           # 条件边路由
```

---

## 工作流程

```
用户输入
   │
   ▼
classify_intent  ← LLM 分类（5 种意图）
   │
   ├── chat ──────────→ agent ────────────────────────────→ END
   ├── tool_call ────→ prepare_tool_context ──→ agent ──→ tool_executor ⇄ agent ──→ END
   ├── use_skill ───→ load_skill ──→ agent ──→ tool_executor ⇄ agent ──→ END
   ├── create_skill ──→ skill_creator ─────────────────────────────→ END
   └── add_skill ────→ add_skill ───────────────────────────────────────────→ END
```

**ReAct 循环**：agent 调用工具 → 工具返回结果 → agent 继续推理，直到无工具调用为止。

**技能切换**：`agent` 输出 `[SWITCH_SKILL: name]` 标记 → `route_after_agent` 检测到 → `load_skill` 节点重新加载目标技能 → 继续执行。

