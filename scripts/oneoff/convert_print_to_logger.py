"""一次性脚本：将 modules/ 下的 print() 替换为日志调用。

规则：
- database.py / config.py / environment.py：含模块级 print（应用上下文外执行）→ 用 `logging` 模块
- 其余文件：print 均在请求作用域内 → 用 `current_app.logger`
- 级别映射：❌/[ERROR]→error；⚠️/[WARN]→warning；含"失败"→error；其余→info
"""
import re
import os

MODULES = r"c:\Users\yc050\Desktop\New_Ethnic_Medicine\modules"
USE_LOGGING = {"database.py", "config.py", "environment.py"}


def level_for(content):
    if "❌" in content or "[ERROR]" in content or "[error]" in content:
        return "error"
    if "⚠️" in content or "[WARN]" in content or "[WARNING]" in content:
        return "warning"
    if "失败" in content:
        return "error"
    return "info"


def _skip_docstring(lines):
    """返回首个模块级 docstring 之后的行索引（无 docstring 则 0）。"""
    if not lines:
        return 0
    first = lines[0].lstrip()
    for q in ('"""', "'''"):
        if first.startswith(q):
            if first.count(q) >= 2:  # 单行 docstring
                return 1
            for i in range(1, len(lines)):
                if q in lines[i]:
                    return i + 1
            return len(lines)
    return 0


def insert_logging_imports(content):
    """在初始 import 块后插入 `import logging` 与 logger 定义。"""
    lines = content.split("\n")
    idx = _skip_docstring(lines)
    last_import = idx - 1
    for i in range(idx, len(lines)):
        s = lines[i].strip()
        if s == "" or s.startswith("#"):
            continue
        if s.startswith("import ") or s.startswith("from "):
            last_import = i
        else:
            break
    insert_at = max(last_import + 1, idx)
    lines.insert(insert_at, "import logging")
    lines.insert(insert_at + 1, "logger = logging.getLogger(__name__)")
    return "\n".join(lines)


def ensure_current_app(content):
    """确保 current_app 可用：补到 `from flask import ...`，或新增一行。"""
    if re.search(r"from flask import [^\n]*current_app", content):
        return content
    m = re.search(r"^(from flask import )([^\n]+)$", content, re.MULTILINE)
    if m:
        existing = m.group(2).rstrip()
        sep = "" if existing.endswith(",") else ", "
        new_line = f"from flask import {existing}{sep}current_app"
        return content[: m.start()] + new_line + content[m.end():]
    # 无 flask import — 在 docstring/空行后插入
    lines = content.split("\n")
    idx = _skip_docstring(lines)
    while idx < len(lines) and lines[idx].strip() == "":
        idx += 1
    lines.insert(idx, "from flask import current_app")
    return "\n".join(lines)


def process_file(path):
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    fname = os.path.basename(path)

    if fname in USE_LOGGING:
        if "import logging" not in content:
            content = insert_logging_imports(content)
        elif "logger = logging.getLogger(__name__)" not in content:
            content = re.sub(
                r"(import logging\n)", r"\1logger = logging.getLogger(__name__)\n",
                content, count=1,
            )
        logger_obj = "logger"
    else:
        content = ensure_current_app(content)
        logger_obj = "current_app.logger"

    lines = content.split("\n")
    new_lines = []
    changed = 0
    for line in lines:
        m = re.match(r"^(\s*)print\((.*)\)\s*$", line)
        if m:
            indent, inner = m.group(1), m.group(2)
            level = level_for(inner)
            new_lines.append(f"{indent}{logger_obj}.{level}({inner})")
            changed += 1
        else:
            new_lines.append(line)

    if changed:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(new_lines))
    return changed


total = 0
for root, _dirs, files in os.walk(MODULES):
    for f in sorted(files):
        if f.endswith(".py"):
            path = os.path.join(root, f)
            n = process_file(path)
            if n:
                print(f"{os.path.relpath(path, MODULES)}: {n} prints converted")
                total += n
print(f"TOTAL: {total} prints converted")
