# Norma — 语义处理器 Agent

Norma 是一个基于 LangGraph 的**语义处理器 Agent**，通过 CLI 或 REST API 对外提供服务。支持任意兼容 Anthropic API 格式的 LLM（如 MiniMax、Claude 等）。

核心能力：6 个原子工具 + 动态技能系统（含 LLM 生成的 Python 自定义工具） + 多轮对话记忆 + 技能切换。

---

## 功能特性

### 原子工具
| 工具 | 说明 |
|------|------|
| `read_file` | 读取文件（限制在 workspace 内） |
| `write_file` | 写入文件（限制在 workspace 内） |
| `delete_file` | 删除文件（限制在 workspace 内） |
| `list_directory` | 列出目录内容 |
| `execute_shell` | 执行 shell 命令（受限沙箱） |
| `web_search` | 联网搜索（Tavily） |
| `clone_git` | 克隆 Git 仓库 |

### 技能系统
技能是 YAML/ Markdown 文件定义的技能包，可以包含自定义 Python 工具（通过沙箱安全执行）。内置技能包括：

| 技能 | 说明 |
|------|------|
| `lunwen` | 中文毕业论文全流程写作 |
| `nature-figure` | 科研图表生成（matplotlib/ggplot2） |
| `code-reviewer` | 代码审查与质量分析 |
| `data-analyzer` | CSV/JSON 数据统计分析 |
| `research-assistant` | 网络研究 + 结构化报告 |
| `text-summarizer` | 文本摘要生成 |
| 其他 Nature 系列技能 | 学术写作辅助全家桶 |

技能支持：
- **创建** — LLM 根据描述生成完整技能定义（含 YAML + Python 代码）
- **导入** — 从文件路径或目录批量导入已有技能
- **切换** — 对话中输出 `[SWITCH_SKILL: name]` 动态切换
- **自定义工具** — 技能可包含 LLM 生成的 `@tool` 函数，通过 AST 沙箱安全执行

### 对话与记忆
- 多轮对话通过 JSON 文件持久化（`workspace/.norma_checkpoints/`）
- 技能切换栈追踪（multi-skill collaboration）

### 安全
- 文件路径沙箱：所有文件操作限制在 `workspace/` 目录内
- Shell 命令沙箱：危险命令（如 `rm -rf /`）被拦截
- 技能代码沙箱：AST 校验 + 受限 builtins 执行，不允许 `import os/eval/exec`

---

## 安装

```bash
git clone <repo-url>
cd Norma
pip install -e .
```

## 配置

在项目根目录创建 `norma.yaml`：

```yaml
api_key: "your-anthropic-compatible-api-key"
base_url: "https://api.minimaxi.com/anthropic"   # 可选，默认使用 Anthropic 官方
model: "MiniMax-M2.7"                            # 主模型
classifier_model: "MiniMax-M2.7"                # 分类器模型（可用更小的）
```

或复制模板后修改：
```bash
cp norma.yaml.example norma.yaml
# 编辑 norma.yaml 填入 api_key
```

## CLI

```bash
# 对话
norma run "帮我读取 README.md"
norma run --skill lunwen "用 lunwen skill 帮我写论文"

# 技能管理
norma skills list
norma skills create "创建一个数据可视化 skill"
norma skills add ./my-skill.yaml
norma skills invoke code-reviewer "审查 src/ 目录"
norma skills delete old-skill

# 配置
norma config setup       # 交互式配置
norma config show        # 查看当前配置（密钥已遮蔽）
norma config set api_key "sk-..."

# 启动 API 服务
norma serve --port 8000
```

## REST API

启动服务后访问 `http://localhost:8000/docs`（FastAPI 文档）：

| 方法 | 路径 | 说明 |
|------|------|------|
| `POST` | `/invoke` | 主入口，发送消息获取响应 |
| `GET` | `/skills` | 列出所有技能 |
| `POST` | `/skills/create` | LLM 创建新技能 |
| `POST` | `/skills/add` | 导入外部技能 |
| `POST` | `/skills/{name}/invoke` | 调用指定技能 |
| `DELETE` | `/skills/{name}` | 删除技能 |
| `GET` | `/health` | 健康检查 |

---

## 项目结构

```
Norma/
├── norma.yaml                  # 用户配置（含密钥，gitignore）
├── norma.yaml.example          # 配置模板
├── pyproject.toml             # 包定义，入口点：norma = src.cli:cli
├── requirements.txt           # 依赖
├── architecture.html          # 系统架构图（Mermaid 渲染）
├── test_smoke.py              # 冒烟测试
├── test_errors.py             # 错误 resilience 测试
├── workspace/                  # 运行时工作目录（gitignore）
│   └── .norma_checkpoints/     # 多轮对话持久化
├── skill_definitions/          # 技能数据仓库
│   ├── code-reviewer.yaml
│   ├── lunwen/                 # 目录型技能（含 SKILL.md）
│   └── ...
└── src/
    ├── config.py              # YAML 配置读取
    ├── state.py               # SemanticState TypedDict
    ├── cli.py                 # Click CLI + astream_events 流式输出
    ├── main.py                # FastAPI 入口
    ├── checkpoint.py          # FileCheckpointSaver（JSON 持久化）
    ├── tools/
    │   ├── atomic.py          # 6 个 @tool 原子工具
    │   └── registry.py       # 动态工具注册表
    ├── skills/
    │   ├── schema.py         # SkillDefinition Pydantic 模型
    │   ├── loader.py         # YAML/Markdown 解析
    │   ├── sandbox.py        # AST 安全校验 + 代码执行
    │   └── manager.py        # 技能 CRUD + load_skill_tools
    ├── graph/
    │   ├── builder.py        # StateGraph 组装
    │   ├── nodes.py          # 7 个 node 函数
    │   └── router.py         # 条件边路由
    └── api/
        ├── routes.py          # 7 个 FastAPI 端点
        └── models.py          # Pydantic 请求/响应模型
```

---

## 工作流程

```
用户输入
   │
   ▼
classify_intent  ← 5 意图分类（chat / tool_call / use_skill / create_skill / add_skill）
   │
   ├── chat ──────────────────→ agent ──────────────────────────→ END
   ├── tool_call ──→ prepare_tool_context ──→ agent ──→ tool_executor ⇄ agent ──→ END
   ├── use_skill ──→ load_skill ──→ agent ──→ tool_executor ⇄ agent ──→ END
   ├── create_skill ──→ skill_creator ─────────────────────────────────→ END
   └── add_skill ──→ add_skill ────────────────────────────────────────→ END
```

**ReAct 循环**：agent 调用工具 → 工具返回结果 → agent 继续推理，直到无工具调用为止。

**技能切换**：agent 可主动输出 `[SWITCH_SKILL: name]` 在对话中途切换技能。

---

## 测试

```bash
# 冒烟测试（不调用 LLM）
python test_smoke.py

# 错误 resilience 测试（16 项，验证无 traceback 泄露）
python test_errors.py
```

---

## 架构图

`architecture.html` 用 Mermaid 绘制了系统架构图、Agent 循环流程图和技能加载流程图，用浏览器打开即可查看。