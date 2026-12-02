---
name: json-formatter
description: 从日志输出中提取和格式化 JSON。当用户提供包含 JSON 的日志行时使用此 skill,如 Android/Java 日志、应用日志、服务器日志等。处理嵌套的 JSON 字符串(双编码 JSON),支持截断日志的精确格式化(不补全)。当用户提到"格式化 JSON"、"解析日志中的 JSON"、"美化 JSON"、"提取 JSON"或粘贴包含 JSON 的日志时触发。
---

# JSON 格式化工具

这个 skill 从日志输出中提取 JSON 并格式化,使其易于阅读。

## 核心规则: 必须输出格式化后的完整 JSON

**这是最高优先级的要求。** 每次调用此 skill 时,必须输出格式化后的完整 JSON 串。不要省略、折叠或跳过任何部分。

## 处理流程

使用 Bash 工具运行 Python 脚本来解析和格式化 JSON。**必须使用脚本处理**,不要手动格式化。

### 步骤 1: 提取 JSON

从日志行中提取 JSON 部分:
- 查找 `{` 或 `[` 作为 JSON 起始位置
- 常见模式: `m={...}`, `data={...}`, `json={...}`, 或直接以 `{` 开头
- 忽略日志前缀(时间戳、PID、日志级别、tag 等)

### 步骤 2: 运行 Python 脚本格式化

**必须**使用以下 Python 脚本模式处理输入:

```python
import json
import sys

raw = r'<提取的JSON字符串>'

def expand_nested(obj):
    """递归展开嵌套的 JSON 字符串"""
    if isinstance(obj, dict):
        return {k: expand_nested(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [expand_nested(item) for item in obj]
    elif isinstance(obj, str):
        stripped = obj.strip()
        if stripped.startswith('{') or stripped.startswith('['):
            try:
                parsed = json.loads(stripped)
                return expand_nested(parsed)
            except (json.JSONDecodeError, ValueError):
                return obj
        return obj
    else:
        return obj

try:
    data = json.loads(raw)
    expanded = expand_nested(data)
    print(json.dumps(expanded, indent=2, ensure_ascii=False))
except json.JSONDecodeError as e:
    print(f"JSON 解析失败: {e}")
    print(f"原始输入: {raw[:500]}")
```

### 步骤 3: 输出结果

**必须**将脚本输出的格式化 JSON 完整地展示给用户,包裹在 ````json` 代码块中。

## 输出规范

1. **必须输出格式化后的完整 JSON** — 硬性要求,不可省略
2. 使用 `json` 代码块包裹输出
3. 2 空格缩进
4. 递归展开所有嵌套的 JSON 字符串(双编码、三编码等)
5. 保持原始数据类型

## 嵌套 JSON 识别

这些字段值通常是嵌套的 JSON 字符串,需要递归解析:
- `commonJson`, `multiScreen`, `multiScreen1/2/3`
- `customizedLayout`, `notifySet`
- `config`, `settings`, `options`
- `data`, `payload`, `metadata`
- 任何值以 `"{` 开头的字段

## 截断处理

**当日志被截断时:**

输入:
```json
{"user":"alice","items":[{"id":1,"name":"item1"},{"id":2,"nam
```

输出(精确到截断点,不补全):
```json
{
  "user": "alice",
  "items": [
    {
      "id": 1,
      "name": "item1"
    },
    {
      "id": 2,
      "nam
```

**重要规则:**
- 绝对不补全截断的 JSON
- 不添加闭合的括号、引号或大括号
- 在截断点停止,保持原始的不完整状态
- 如果截断发生在字符串中间,保持字符串未闭合状态

## 错误处理

- JSON 完全无效时: 告知用户并提供原始输入前 500 字符
- 部分嵌套解析失败: 跳过该部分,继续格式化其余内容
- 明确说明哪些部分格式化失败

## 注意事项

- 始终使用中文与用户交互
- **必须输出格式化后的 JSON 串**,这是不可省略的步骤
- 使用 Python 脚本处理,确保准确性
