#!/usr/bin/env python3
"""芽语言文档网站生成器（v0.5）。

用法：
    python tools/build_site.py [--out site]

把 docs/ 下的入门教程、语言规范、错误码手册与开发方案转换为静态 HTML，
同时生成首页与样式表。只依赖 Python 标准库，生成结果可直接用任意静态服务器预览：

    python tools/build_site.py
    python -m http.server 8000 -d site
"""

from __future__ import annotations

import argparse
import html
import os
import re
import sys
from pathlib import Path

from playground_page import copy_pyodide_package, render_playground_body

ROOT = Path(__file__).resolve().parents[1]

DOC_PAGES = [
    {"slug": "getting-started", "title": "入门教程", "source": "GETTING_STARTED.md"},
    {"slug": "spec", "title": "语言规范", "source": "SPEC.md"},
    {"slug": "errors", "title": "错误码手册", "source": "ERRORS.md"},
    {"slug": "plan", "title": "开发方案", "source": "PLAN.md"},
]

_NAV = [
    ("index.html", "首页"),
    ("playground.html", "在线演练场"),
    ("getting-started.html", "入门教程"),
    ("spec.html", "语言规范"),
    ("errors.html", "错误码手册"),
    ("plan.html", "开发方案"),
]

_LIST_RE = re.compile(r"^(\s*)([-*]|\d+\.)\s+(.*)$")


def _read_version(root: Path) -> str:
    init = (root / "src" / "ya" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', init)
    return match.group(1) if match else "0.0.0"


def _rewrite_href(href: str, link_map: dict[str, str]) -> str:
    if href.startswith(("http://", "https://", "#", "mailto:")):
        return href
    target, _, anchor = href.partition("#")
    base = Path(target).name
    mapped = link_map.get(base)
    if mapped is not None:
        return mapped + ("#" + anchor if anchor else "")
    if target.startswith("../"):
        return target[3:] + ("#" + anchor if anchor else "")
    return href


class _Inline:
    def __init__(self, link_map: dict[str, str]) -> None:
        self.link_map = link_map

    @staticmethod
    def _emph(text: str) -> str:
        text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
        return re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", text)

    def render(self, text: str) -> str:
        tokens: list[str] = []

        def stash(rendered: str) -> str:
            tokens.append(rendered)
            return f"\x00{len(tokens) - 1}\x00"

        def code_sub(match: re.Match[str]) -> str:
            return stash("<code>" + html.escape(match.group(1)) + "</code>")

        def link_sub(match: re.Match[str]) -> str:
            label = self._emph(html.escape(match.group(1), quote=False))
            href = _rewrite_href(match.group(2).strip(), self.link_map)
            return stash(f'<a href="{html.escape(href, quote=True)}">{label}</a>')

        text = re.sub(r"`([^`]*)`", code_sub, text)
        text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link_sub, text)
        text = html.escape(text, quote=False)
        text = self._emph(text)
        while "\x00" in text:
            replaced = re.sub(r"\x00(\d+)\x00", lambda m: tokens[int(m.group(1))], text)
            if replaced == text:
                break
            text = replaced
        return text


def _split_table_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    cells: list[str] = []
    buf: list[str] = []
    in_code = False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            buf.append(ch)
            i += 1
            continue
        if ch == "|" and not in_code:
            cells.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _is_table_sep(line: str) -> bool:
    stripped = line.strip()
    if not stripped.startswith("|"):
        return False
    cells = _split_table_row(stripped)
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c) for c in cells)


def _table_aligns(line: str) -> list[str]:
    aligns: list[str] = []
    for cell in _split_table_row(line):
        cell = cell.strip()
        if cell.startswith(":") and cell.endswith(":"):
            aligns.append("center")
        elif cell.endswith(":"):
            aligns.append("right")
        elif cell.startswith(":"):
            aligns.append("left")
        else:
            aligns.append("left")
    return aligns


def _render_list(lines: list[str], start: int, inline) -> tuple[str, int]:
    entries: list[tuple[int, bool, str]] = []
    i = start
    while i < len(lines):
        raw = lines[i]
        if not raw.strip():
            break
        match = _LIST_RE.match(raw)
        if match is None:
            if entries and raw.startswith(" ") and len(raw) - len(raw.lstrip()) > entries[-1][0]:
                indent, ordered, text = entries[-1]
                entries[-1] = (indent, ordered, text + " " + raw.strip())
                i += 1
                continue
            break
        entries.append((len(match.group(1)), match.group(2).endswith("."), match.group(3).strip()))
        i += 1
    return _render_entries(entries, inline), i


def _render_entries(entries: list[tuple[int, bool, str]], inline) -> str:
    out: list[str] = []
    idx = 0
    while idx < len(entries):
        base_indent, ordered, _ = entries[idx]
        tag = "ol" if ordered else "ul"
        out.append(f"<{tag}>")
        while idx < len(entries) and entries[idx][0] == base_indent and entries[idx][1] == ordered:
            text = entries[idx][2]
            j = idx + 1
            while j < len(entries) and entries[j][0] > base_indent:
                j += 1
            nested = entries[idx + 1:j]
            out.append("<li>" + inline(text) + (_render_entries(nested, inline) if nested else "") + "</li>")
            idx = j
        out.append(f"</{tag}>")
    return "".join(out)


def _starts_block(lines: list[str], i: int) -> bool:
    stripped = lines[i].strip()
    if not stripped:
        return True
    if stripped.startswith(("```", ">", "|", "#")):
        return True
    if re.fullmatch(r"(\*\*\*|---|___)", stripped):
        return True
    if _LIST_RE.match(lines[i]):
        return True
    if i + 1 < len(lines) and _is_table_sep(lines[i + 1]):
        return True
    return False


def render_markdown(text: str, link_map: dict[str, str] | None = None) -> tuple[str, list[tuple[int, str, str]]]:
    """把简化 Markdown 转为 HTML 正文与目录条目 (level, id, 标题)。"""
    inline = _Inline(link_map or {}).render
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    toc: list[tuple[int, str, str]] = []
    heading_count = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            i += 1
            code_lines: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < len(lines):
                i += 1
            code = "\n".join(code_lines)
            lang_attr = f' class="language-{html.escape(lang)}"' if lang else ""
            label = f'<div class="code-lang">{html.escape(lang)}</div>' if lang else ""
            out.append(f'<div class="code-block">{label}<pre><code{lang_attr}>'
                       f'{html.escape(code)}</code></pre></div>')
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            heading_count += 1
            hid = f"h-{heading_count}"
            content = inline(heading.group(2).strip())
            out.append(f'<h{level} id="{hid}">{content}</h{level}>')
            if level in (2, 3):
                plain = re.sub(r"<[^>]+>", "", content)
                toc.append((level, hid, plain))
            i += 1
            continue

        if re.fullmatch(r"(\*\*\*|---|___)", stripped):
            out.append("<hr>")
            i += 1
            continue

        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                q = lines[i].strip()[1:]
                if q.startswith(" "):
                    q = q[1:]
                if q.strip():
                    quote_lines.append(inline(q.strip()))
                i += 1
            out.append("<blockquote><p>" + "<br>".join(quote_lines) + "</p></blockquote>")
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and _is_table_sep(lines[i + 1]):
            header = _split_table_row(lines[i])
            aligns = _table_aligns(lines[i + 1])
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_table_row(lines[i]))
                i += 1
            parts = ['<div class="table-wrap"><table><thead><tr>']
            for idx, cell in enumerate(header):
                align = aligns[idx] if idx < len(aligns) else "left"
                parts.append(f'<th style="text-align:{align}">{inline(cell)}</th>')
            parts.append("</tr></thead><tbody>")
            for row in rows:
                parts.append("<tr>")
                for idx, cell in enumerate(row):
                    align = aligns[idx] if idx < len(aligns) else "left"
                    parts.append(f'<td style="text-align:{align}">{inline(cell)}</td>')
                parts.append("</tr>")
            parts.append("</tbody></table></div>")
            out.append("".join(parts))
            continue

        if _LIST_RE.match(line):
            html_list, i = _render_list(lines, i, inline)
            out.append(html_list)
            continue

        para: list[str] = [lines[i].strip()]
        i += 1
        while i < len(lines) and lines[i].strip() and not _starts_block(lines, i):
            para.append(lines[i].strip())
            i += 1
        out.append("<p>" + inline(" ".join(para)) + "</p>")
    return "\n".join(out), toc


def _home_body(version: str) -> str:
    return f"""
<section class="hero">
  <div class="hero-kicker">一芽初生，终成大树</div>
  <h1>芽语言（Ya）</h1>
  <p class="hero-lead">写给中文普通人的<strong>静态强类型</strong>编程语言：源码后缀 <code>.ya</code>，语法朴素，报错说人话，让人从第一行代码起就把「类型」这件事想清楚。</p>
  <div class="hero-actions">
    <a class="btn primary" href="playground.html">▶ 在线演练场（免安装）</a>
    <a class="btn" href="getting-started.html">30 分钟入门</a>
    <a class="btn" href="spec.html">看语言规范</a>
    <a class="btn" href="errors.html">查错误码</a>
  </div>
  <div class="hero-meta">当前版本 v{html.escape(version)} · MIT License · 原型期用 Python 实现</div>
</section>

<section class="features">
  <div class="card">
    <h3>编译通过，就是类型安全</h3>
    <p>没有隐式转换、没有 <code>null</code>，空值用 <code>Option&lt;T&gt;</code>，失败用 <code>Result&lt;T, E&gt;</code>；类型错误在运行前就被拦下。</p>
  </div>
  <div class="card">
    <h3>报错说人话</h3>
    <p>每条报错都是四段式：错误码 + 位置 + 代码片段 + 可操作的修改建议，并配有完整错误码手册。</p>
  </div>
  <div class="card">
    <h3>小内核、大标准库</h3>
    <p>函数与数据是核心，六个标准库模块覆盖文本、列表、映射、数学、输入输出与测试；还有 <code>ya fmt</code>、<code>ya test</code>、<code>ya repl</code>，以及把程序编译成网页小工具的 <code>ya build</code>。</p>
  </div>
</section>

<section class="quickstart">
  <h2>几条命令跑起来</h2>
  <div class="code-block"><div class="code-lang">ya</div><pre><code class="language-ya">fn main() {{
    print("你好，世界！")
}}</code></pre></div>
  <div class="code-block"><div class="code-lang">bash</div><pre><code class="language-bash">PYTHONPATH=src python -m ya run examples/01_hello.ya
PYTHONPATH=src python -m ya repl
PYTHONPATH=src python -m ya new hello-web   # 生成项目骨架
PYTHONPATH=src python -m ya build examples/12_tip_calc.ya  # 生成浏览器小工具</code></pre></div>
  <p>入门后可以看看 <a href="spec.html">语言规范</a> 与 <a href="errors.html">错误码手册</a>；想了解项目下一步要去哪里，读 <a href="plan.html">开发方案</a>。</p>
</section>

<section class="doc-links">
  <h2>文档三件套</h2>
  <div class="doc-grid">
    <a class="doc-card" href="getting-started.html">
      <span class="doc-tag">教程</span>
      <h3>半小时入门</h3>
      <p>从装好编译器到写出第一个能交互的小程序，再到发布浏览器小工具，9 个步骤全部可直接运行。</p>
    </a>
    <a class="doc-card" href="spec.html">
      <span class="doc-tag">规范</span>
      <h3>语言规范</h3>
      <p>词法、类型、声明、表达式、模块与全部已确定的待定问题结论。</p>
    </a>
    <a class="doc-card" href="errors.html">
      <span class="doc-tag">手册</span>
      <h3>错误码手册</h3>
      <p>每个错误码都配「坏例子 + 改好的例子」，报错文案与快照一一对应。</p>
    </a>
  </div>
</section>
"""


_CSS = """\
:root {
  --bg: #f5faf5;
  --surface: #ffffff;
  --ink: #17231d;
  --muted: #5d6f64;
  --green: #1f7a4d;
  --green-dark: #145737;
  --green-soft: #e4f3ea;
  --border: #d9e6dd;
  --code-bg: #0f2419;
  --code-ink: #e6f4eb;
  --radius: 14px;
  --max: 1180px;
  --font: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
          "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  --mono: "SFMono-Regular", "JetBrains Mono", Consolas, "Liberation Mono", monospace;
}

* { box-sizing: border-box; }

html { scroll-behavior: smooth; }

body {
  margin: 0;
  font-family: var(--font);
  color: var(--ink);
  background: var(--bg);
  line-height: 1.75;
  -webkit-font-smoothing: antialiased;
}

a { color: var(--green-dark); text-decoration: none; }
a:hover { text-decoration: underline; }

.site-header {
  position: sticky;
  top: 0;
  z-index: 20;
  background: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--border);
}

.header-inner {
  max-width: var(--max);
  margin: 0 auto;
  padding: 12px 24px;
  display: flex;
  align-items: center;
  gap: 24px;
  flex-wrap: wrap;
}

.brand {
  display: flex;
  align-items: baseline;
  gap: 10px;
  color: var(--ink);
  font-weight: 700;
  font-size: 20px;
  letter-spacing: 0.02em;
}
.brand:hover { text-decoration: none; }
.brand-mark {
  display: inline-flex;
  width: 30px;
  height: 30px;
  align-items: center;
  justify-content: center;
  border-radius: 9px;
  background: var(--green);
  color: #fff;
  font-size: 16px;
}
.brand-sub { font-size: 12px; font-weight: 500; color: var(--muted); }

.top-nav { display: flex; gap: 6px; flex-wrap: wrap; margin-left: auto; }
.top-nav a {
  padding: 6px 12px;
  border-radius: 999px;
  color: var(--muted);
  font-size: 14px;
}
.top-nav a:hover { background: var(--green-soft); color: var(--green-dark); text-decoration: none; }
.top-nav a.active { background: var(--green); color: #fff; }

.layout {
  max-width: var(--max);
  margin: 0 auto;
  padding: 36px 24px 64px;
}
.layout.has-sidebar {
  display: grid;
  grid-template-columns: 230px minmax(0, 1fr);
  gap: 40px;
  align-items: start;
}

.sidebar {
  position: sticky;
  top: 84px;
  border: 1px solid var(--border);
  background: var(--surface);
  border-radius: var(--radius);
  padding: 18px 16px;
  max-height: calc(100vh - 110px);
  overflow: auto;
}
.sidebar-title {
  font-size: 12px;
  font-weight: 700;
  color: var(--muted);
  letter-spacing: 0.08em;
  margin-bottom: 10px;
}
.toc { display: flex; flex-direction: column; gap: 4px; }
.toc a {
  display: block;
  font-size: 13px;
  line-height: 1.5;
  color: var(--muted);
  padding: 4px 8px;
  border-radius: 8px;
}
.toc a:hover { background: var(--green-soft); color: var(--green-dark); text-decoration: none; }
.toc-l3 { padding-left: 20px !important; font-size: 12.5px !important; }

.content {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 36px 44px 48px;
  min-width: 0;
  box-shadow: 0 8px 30px rgba(20, 87, 55, 0.04);
}

.content > :first-child { margin-top: 0; }
.content h1 { font-size: 34px; line-height: 1.3; margin: 0 0 18px; letter-spacing: -0.01em; }
.content h2 {
  font-size: 24px;
  margin: 40px 0 14px;
  padding-top: 8px;
  border-top: 1px solid var(--border);
  scroll-margin-top: 84px;
}
.content h3 { font-size: 19px; margin: 28px 0 10px; scroll-margin-top: 84px; }
.content h4 { font-size: 16px; margin: 22px 0 8px; }
.content p { margin: 12px 0; }
.content ul, .content ol { padding-left: 1.5em; margin: 12px 0; }
.content li { margin: 5px 0; }
.content hr { border: 0; border-top: 1px solid var(--border); margin: 32px 0; }
.content strong { color: #0f3d27; }

.content blockquote {
  margin: 18px 0;
  padding: 12px 18px;
  border-left: 4px solid var(--green);
  background: var(--green-soft);
  border-radius: 0 10px 10px 0;
  color: #244536;
}
.content blockquote p { margin: 0; }

code {
  font-family: var(--mono);
  font-size: 0.9em;
  background: var(--green-soft);
  color: #124a2f;
  padding: 0.12em 0.38em;
  border-radius: 5px;
}
.code-block {
  margin: 18px 0;
  border-radius: 12px;
  overflow: hidden;
  background: var(--code-bg);
  box-shadow: 0 10px 26px rgba(15, 36, 25, 0.12);
}
.code-lang {
  padding: 6px 14px;
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #9fc9b3;
  background: rgba(255, 255, 255, 0.06);
}
.code-block pre {
  margin: 0;
  padding: 14px 16px 16px;
  overflow-x: auto;
  font-size: 13.5px;
  line-height: 1.65;
}
.code-block code {
  background: transparent;
  color: var(--code-ink);
  padding: 0;
  font-size: inherit;
}

.table-wrap { overflow-x: auto; margin: 18px 0; }
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
  background: var(--surface);
}
th, td {
  border: 1px solid var(--border);
  padding: 9px 12px;
  vertical-align: top;
  text-align: left;
}
th { background: var(--green-soft); color: #124a2f; font-weight: 600; }
tbody tr:nth-child(even) td { background: #fafdfa; }

.hero {
  max-width: 980px;
  margin: 12px auto 0;
  text-align: center;
  padding: 46px 24px 26px;
}
.hero-kicker {
  display: inline-block;
  font-size: 13px;
  letter-spacing: 0.14em;
  color: var(--green-dark);
  background: var(--green-soft);
  padding: 5px 14px;
  border-radius: 999px;
}
.hero h1 { font-size: 52px; line-height: 1.15; margin: 18px 0 16px; letter-spacing: -0.02em; }
.hero-lead { max-width: 760px; margin: 0 auto; font-size: 18px; color: #34473d; }
.hero-lead code { font-size: 0.95em; }
.hero-actions { display: flex; justify-content: center; gap: 12px; flex-wrap: wrap; margin: 26px 0 16px; }
.btn {
  display: inline-block;
  padding: 10px 20px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--green-dark);
  font-weight: 600;
  font-size: 15px;
  transition: transform 0.12s ease, box-shadow 0.12s ease;
}
.btn:hover { text-decoration: none; transform: translateY(-1px); box-shadow: 0 8px 18px rgba(20, 87, 55, 0.12); }
.btn.primary { background: var(--green); border-color: var(--green); color: #fff; }
.hero-meta { font-size: 13px; color: var(--muted); }

.features {
  max-width: 1040px;
  margin: 26px auto 0;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 18px;
  padding: 0 24px;
}
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 22px 22px 18px;
}
.card h3 { margin: 0 0 8px; font-size: 17px; color: #124a2f; }
.card p { margin: 0; font-size: 14.5px; color: #3f5147; }

.quickstart, .doc-links {
  max-width: 920px;
  margin: 40px auto 0;
  padding: 0 24px;
}
.quickstart h2, .doc-links h2 { font-size: 26px; margin: 0 0 10px; }
.doc-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin-top: 16px;
}
.doc-card {
  display: block;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px;
  color: var(--ink);
  transition: transform 0.12s ease, box-shadow 0.12s ease, border-color 0.12s ease;
}
.doc-card:hover {
  text-decoration: none;
  transform: translateY(-2px);
  border-color: #a9d2ba;
  box-shadow: 0 12px 26px rgba(20, 87, 55, 0.1);
}
.doc-tag {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--green-dark);
  background: var(--green-soft);
  padding: 2px 8px;
  border-radius: 999px;
  margin-bottom: 8px;
}
.doc-card h3 { margin: 0 0 6px; font-size: 17px; }
.doc-card p { margin: 0; font-size: 14px; color: var(--muted); }

.site-footer {
  max-width: var(--max);
  margin: 0 auto;
  padding: 28px 24px 40px;
  text-align: center;
  font-size: 13px;
  color: var(--muted);
  border-top: 1px solid var(--border);
}

@media (max-width: 900px) {
  .layout.has-sidebar { grid-template-columns: 1fr; gap: 20px; }
  .sidebar { position: static; max-height: none; }
  .content { padding: 26px 22px 34px; }
  .features, .doc-grid { grid-template-columns: 1fr; }
  .hero h1 { font-size: 38px; }
  .hero-lead { font-size: 16px; }
}

@media print {
  .site-header, .sidebar, .site-footer { display: none; }
  .layout.has-sidebar { display: block; }
  .content { border: 0; box-shadow: none; padding: 0; }
  .code-block { box-shadow: none; }
}
"""


def _shell(title: str, body: str, active: str, toc: list[tuple[int, str, str]] | None,
           version: str, is_home: bool = False, full_width: bool = False) -> str:
    nav = "".join(
        f'<a class="{"active" if href == active else ""}" href="{href}">{label}</a>'
        for href, label in _NAV
    )
    toc_html = ""
    if toc:
        entries = "".join(
            f'<a class="toc-l{level}" href="#{hid}">{html.escape(label)}</a>'
            for level, hid, label in toc
        )
        toc_html = (
            '<aside class="sidebar"><div class="sidebar-title">本页目录</div>'
            f'<nav class="toc">{entries}</nav></aside>'
        )
    layout_class = "layout" if (is_home or full_width or not toc) else "layout has-sidebar"
    if is_home:
        content = f'<div class="home">{body}</div>'
    elif full_width:
        content = body
    else:
        content = f'<article class="content">{body}</article>'
    full_title = f"{title} · 芽语言（Ya）" if title != "首页" else "芽语言（Ya）——写给中文普通人的静态强类型编程语言"
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="芽语言（Ya）：写给中文普通人的静态强类型编程语言。">
  <title>{html.escape(full_title)}</title>
  <link rel="stylesheet" href="assets/style.css">
</head>
<body>
  <header class="site-header">
    <div class="header-inner">
      <a class="brand" href="index.html">
        <span class="brand-mark">芽</span>
        <span>芽语言</span>
        <span class="brand-sub">Ya v{html.escape(version)}</span>
      </a>
      <nav class="top-nav">{nav}</nav>
    </div>
  </header>
  <main class="{layout_class}">
    {toc_html}
    {content}
  </main>
  <footer class="site-footer">
    芽语言（Ya）· 一芽初生，终成大树 · MIT License · 由 <code>tools/build_site.py</code> 生成
  </footer>
</body>
</html>
"""


def build_site(root: Path | None = None, out: Path | None = None,
               pyodide_base: str | None = None,
               local_pyodide_dir: Path | None = None) -> list[Path]:
    """生成整个文档网站，返回所有写出的文件路径。"""
    root = (root or ROOT).resolve()
    out = out or (root / "site")
    out = out.resolve()
    docs_dir = root / "docs"
    version = _read_version(root)

    link_map = {page["source"]: page["slug"] + ".html" for page in DOC_PAGES}
    link_map["README.md"] = "index.html"

    out.mkdir(parents=True, exist_ok=True)
    assets_dir = out / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    css_path = assets_dir / "style.css"
    css_path.write_text(_CSS, encoding="utf-8", newline="\n")
    written.append(css_path)

    index_path = out / "index.html"
    index_path.write_text(
        _shell("首页", _home_body(version), "index.html", None, version, is_home=True),
        encoding="utf-8", newline="\n",
    )
    written.append(index_path)

    playground_path = out / "playground.html"
    local_files: list[Path] = []
    if local_pyodide_dir is not None:
        local_files = copy_pyodide_package(Path(local_pyodide_dir), out / "pyodide")
    effective_base = None if local_pyodide_dir is not None else (
        pyodide_base or os.environ.get("YA_PYODIDE_BASE") or None
    )
    playground_path.write_text(
        _shell("在线演练场", render_playground_body(
            root, pyodide_base=effective_base, local_pyodide=local_pyodide_dir is not None,
        ), "playground.html", None, version, full_width=True),
        encoding="utf-8", newline="\n",
    )
    written.append(playground_path)
    written.extend(local_files)

    for page in DOC_PAGES:
        source = docs_dir / page["source"]
        markdown = source.read_text(encoding="utf-8")
        body, toc = render_markdown(markdown, link_map)
        target = out / f"{page['slug']}.html"
        target.write_text(
            _shell(page["title"], body, f"{page['slug']}.html", toc, version),
            encoding="utf-8", newline="\n",
        )
        written.append(target)
    _build_nursery(root, out)
    return written


def _build_nursery(root: Path, out: Path) -> list[Path]:
    """把 nursery/packages/ 下的官方示例包打成 zip 并生成 site/nursery/index.json 与浏览页。"""
    import tempfile

    src_path = str(root / "src")
    if src_path not in sys.path:
        sys.path.insert(0, src_path)
    from ya.registry import pack_project, write_to_index

    nursery_dir = out / "nursery"
    nursery_dir.mkdir(parents=True, exist_ok=True)
    pkg_root = root / "nursery" / "packages"
    written: list[Path] = []
    if not pkg_root.is_dir():
        return written

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for pkg_dir in sorted(pkg_root.iterdir()):
            if pkg_dir.is_dir() and (pkg_dir / "ya.toml").is_file():
                zip_path, digest = pack_project(pkg_dir, tmp_dir)
                write_to_index(zip_path, nursery_dir, digest)
                written.append(nursery_dir / zip_path.name)
    written.append(nursery_dir / "index.json")

    body = f"""
<div class="home">
<section class="hero">
  <div class="hero-kicker">静态芽圃 · 按精确版本拉取</div>
  <h1>官方在线芽圃</h1>
  <p class="hero-lead">这是一个纯静态包索引（无需服务器数据库）：<code>index.json</code> 记录包名、版本、zip 下载地址与 sha256 校验值，配合芽语言 v0.8+ 的 <code>ya fetch</code> 或自动拉取使用。</p>
</section>
<section class="quickstart">
  <h2>1. 在项目的 ya.toml 里配置芽圃索引</h2>
  <div class="code-block"><div class="code-lang">toml</div><pre><code>[registry]
url = "https://qianchengyuan.github.io/ya-lang/nursery/index.json"

[dependencies]
text_tools = "0.1.0"
num_stats = "0.1.0"</code></pre></div>
  <h2>2. 拉取依赖并运行</h2>
  <div class="code-block"><div class="code-lang">bash</div><pre><code>ya fetch      # 预拉取到本地缓存（~/.ya/cache），之后可离线运行
ya run        # 在 src/main.ya 中写 use text_tools 即可使用</code></pre></div>
  <h2>3. 当前收录的包</h2>
  <div class="doc-grid">
    <div class="doc-card"><span class="doc-tag">v0.1.0</span><h3><code>text_tools</code></h3><p>文本小工具：repeat_text（重复文本）、exclaim（加感叹号）、quote_each（列表加括号拼接）。</p></div>
    <div class="doc-card"><span class="doc-tag">v0.1.0</span><h3><code>num_stats</code></h3><p>数值小统计：average_int（整数列表均值）、is_even（判断奇偶）。</p></div>
  </div>
  <p>原始文件：<a href="index.json">index.json</a> · <a href="text_tools-0.1.0.zip">text_tools-0.1.0.zip</a> · <a href="num_stats-0.1.0.zip">num_stats-0.1.0.zip</a></p>
</section>
</div>
"""
    page_path = nursery_dir / "index.html"
    page_path.write_text(
        _shell("官方芽圃", body, "", None, _read_version(root), full_width=True),
        encoding="utf-8", newline="\n",
    )
    written.append(page_path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成芽语言文档网站")
    parser.add_argument("--out", default=str(ROOT / "site"), help="输出目录（默认仓库下的 site/）")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--pyodide-base", default=None,
                       help="自定义 Pyodide 镜像根 URL（也可用环境变量 YA_PYODIDE_BASE）")
    group.add_argument("--local-pyodide", default=None,
                       help="本地 Pyodide npm 包解压目录（含 pyodide.js），复制到站点 pyodide/ 实现离线同源部署")
    args = parser.parse_args(argv)
    out = Path(args.out)
    if not out.is_absolute():
        out = Path.cwd() / out
    try:
        written = build_site(ROOT, out, pyodide_base=args.pyodide_base,
                             local_pyodide_dir=Path(args.local_pyodide) if args.local_pyodide else None)
    except (ValueError, OSError) as exc:
        print(f"错误：生成网站失败：{exc}", file=sys.stderr)
        return 1
    print(f"文档网站已生成：{out}")
    print(f"共 {len(written)} 个文件（首页、在线演练场、{len(DOC_PAGES)} 篇文档、样式表）。")
    print(f"本地预览：python -m http.server 8000 -d {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
