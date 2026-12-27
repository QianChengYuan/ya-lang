"""在线演练场页面生成器（v0.6）。

由 tools/build_site.py 调用，把 src/ya/*.py、stdlib/*.ya 与精选示例
内嵌为 JSON 数据，页面在浏览器中通过 Pyodide（WASM CPython）执行
src/ya/playground.py，与本地 `ya run` 行为一致。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

# 固定 Pyodide 版本，保证可复现（文件已核实存在于 jsDelivr npm 包中）
PYODIDE_VERSION = "314.0.8"
PYODIDE_BASE = f"https://cdn.jsdelivr.net/npm/pyodide@{PYODIDE_VERSION}"

_EXAMPLE_SPECS = [
    ("hello", "01 · 你好世界", "01_hello.ya"),
    ("factorial", "02 · 阶乘与函数", "02_factorial.ya"),
    ("shapes", "05 · 枚举与 match", "05_shapes.ya"),
    ("list", "07 · 列表与循环", "07_list_fruit.ya"),
    ("mixed", "10 · 中文标识符混用", "10_mixed_names.ya"),
    ("tip", "12 · 小费计算器（交互输入）", "12_tip_calc.ya"),
]


_ERROR_DEMO = '''# 故意写错：让编译器用中文告诉你怎么改
fn main() {
    let price = "十二元"
    let total = price + 1
    print(total)
}
'''


def build_payload(root: Path, pyodide_base: str | None = None,
                  local_pyodide: bool = False) -> dict:
    py_files: dict[str, str] = {}
    for p in sorted((root / "src" / "ya").glob("*.py")):
        py_files[f"src/ya/{p.name}"] = p.read_text(encoding="utf-8")

    stdlib_files: dict[str, str] = {}
    for p in sorted((root / "stdlib").glob("*.ya")):
        stdlib_files[f"stdlib/{p.name}"] = p.read_text(encoding="utf-8")

    examples = []
    for ex_id, label, filename in _EXAMPLE_SPECS:
        examples.append({
            "id": ex_id, "label": label,
            "code": (root / "examples" / filename).read_text(encoding="utf-8"),
        })
    examples.append({
        "id": "error-demo", "label": "★ 看中文报错长什么样",
        "code": _ERROR_DEMO,
    })
    return {
        "pyFiles": py_files,
        "stdlibFiles": stdlib_files,
        "examples": examples,
        "pyodideScript": ("pyodide/pyodide.js" if local_pyodide
                          else f"{(pyodide_base or PYODIDE_BASE).rstrip('/')}/pyodide.js"),
        "pyodideIndex": ("pyodide/" if local_pyodide
                         else f"{(pyodide_base or PYODIDE_BASE).rstrip('/')}/"),
    }


def copy_pyodide_package(source_dir: Path, target_dir: Path) -> list[Path]:
    """把官方 npm 包解压后的目录（含 pyodide.js）完整复制到站点 pyodide/ 下供同源离线加载。"""
    source_dir = Path(source_dir).resolve()
    if not source_dir.is_dir() or not (source_dir / "pyodide.js").is_file():
        raise ValueError(
            f"{source_dir} 不是有效的 Pyodide 解压目录（需要包含 pyodide.js，"
            "请先 npm pack pyodide 并解压得到 package/ 目录）"
        )
    copied: list[Path] = []
    for src in sorted(source_dir.rglob("*")):
        if not src.is_file():
            continue
        dst = target_dir / src.relative_to(source_dir)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(dst)
    return copied


def render_playground_body(root: Path, pyodide_base: str | None = None,
                           local_pyodide: bool = False) -> str:
    data_json = json.dumps(build_payload(root, pyodide_base, local_pyodide),
                           ensure_ascii=False).replace("</", "<\\/")
    boot_json = json.dumps(_BOOTSTRAP_PY, ensure_ascii=False).replace("</", "<\\/")
    return (
        _TEMPLATE
        .replace("/*__PAYLOAD__*/null", data_json, 1)
        .replace("BOOTSTRAP_PLACEHOLDER", boot_json, 1)
    )


_BOOTSTRAP_PY = r"""
import os
import sys
from pathlib import Path

ROOT_DIR = Path("/ya-playground")
ROOT_DIR.mkdir(parents=True, exist_ok=True)
for _rel, _content in __YA_PY_FILES__.items():
    _p = ROOT_DIR / _rel
    _p.parent.mkdir(parents=True, exist_ok=True)
    _p.write_text(_content, encoding="utf-8", newline="\n")
for _rel, _content in __YA_STDLIB_FILES__.items():
    _p = ROOT_DIR / _rel
    _p.parent.mkdir(parents=True, exist_ok=True)
    _p.write_text(_content, encoding="utf-8", newline="\n")
os.chdir(str(ROOT_DIR))
if str(ROOT_DIR / "src") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "src"))
import ya.playground as _pg
""".strip()


_TEMPLATE = r"""<style>
.pg-intro { margin: 0 0 16px; }
.pg-intro h1 { margin: 0 0 4px; font-size: 25px; letter-spacing: -0.02em; color: var(--green-dark, #0d4c30); }
.pg-intro p { margin: 4px 0; color: var(--muted, #5b6d63); font-size: 13.5px; }
.pg-badge {
  display: inline-block; margin-left: 10px; vertical-align: middle;
  font-size: 11px; font-weight: 650; color: var(--green-dark, #0d4c30);
  background: var(--green-soft, #e9f6ee); border: 1px solid #cde6d7;
  padding: 2px 9px; border-radius: 999px;
}
.pg-card {
  background: #fff; border: 1px solid var(--border, #e2eae4); border-radius: 16px;
  padding: 14px 16px 16px;
  box-shadow: 0 1px 2px rgba(15, 40, 27, 0.04), 0 14px 34px rgba(15, 40, 27, 0.06);
}
.pg-toolbar {
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
  padding: 9px 11px; margin-bottom: 14px;
  background: #f7faf8; border: 1px solid var(--border, #e2eae4); border-radius: 12px;
}
.pg-toolbar select {
  padding: 8px 12px; border-radius: 8px; border: 1px solid #cddcd2;
  background: #fff; font-size: 13.5px; font-weight: 550; color: #16221c; max-width: 100%;
}
.pg-btn {
  appearance: none; border: 1px solid #d4e2d8; background: #fff; color: #1d3b2c;
  padding: 8px 13px; border-radius: 8px; font-size: 13.5px; font-weight: 600; cursor: pointer;
  font-family: inherit; transition: background .15s, border-color .15s, transform .15s;
}
.pg-btn:hover:not(:disabled) { background: #e9f6ee; border-color: #9ec7ab; transform: translateY(-1px); }
.pg-btn:disabled { opacity: .55; cursor: wait; transform: none; }
.pg-btn.pg-primary {
  background: linear-gradient(135deg, #1a8b57, #0f5f3c); border-color: #0f5f3c;
  color: #fff; box-shadow: 0 3px 8px rgba(13, 91, 55, 0.18);
}
.pg-btn.pg-primary:hover:not(:disabled) { background: linear-gradient(135deg, #167a4b, #0c5132); }
.pg-btn-sm { padding: 5px 10px; font-size: 12px; border-radius: 7px; }
.pg-status {
  font-size: 12.5px; color: #5b6d63; margin-left: auto;
  padding: 4px 10px; border-radius: 999px; background: #eef5f0;
}
.pg-status::before { content: ""; display: inline-block; width: 6px; height: 6px; margin-right: 7px; border-radius: 50%; background: #2eb872; vertical-align: middle; }
.pg-status.pg-err { color: #a3261d; background: #fff0ed; }
.pg-status.pg-err::before { background: #e05a4d; }
.pg-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 14px; align-items: start; }
@media (max-width: 980px) { .pg-grid { grid-template-columns: 1fr; } }
.pg-label { display: flex; justify-content: space-between; align-items: baseline; font-size: 13.5px; font-weight: 700; margin-bottom: 8px; color: var(--green-dark, #0d4c30); }
.pg-label span { font-weight: 400; font-size: 12px; color: #768a7e; }
.pg-editor {
  width: 100%; height: 500px; resize: vertical; box-sizing: border-box;
  padding: 14px 16px; border-radius: 12px; border: 1px solid #234636;
  background: #0d1a15; color: #dff5e8; caret-color: #c7ef7e;
  font-family: "Cascadia Code", "JetBrains Mono", Consolas, "Courier New", monospace;
  font-size: 13.5px; line-height: 1.7; tab-size: 4; white-space: pre; overflow: auto;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04), 0 8px 20px rgba(10, 32, 22, 0.1);
}
.pg-editor:focus { outline: 2px solid #4ba872; outline-offset: 1px; }

/* 右侧一体化运行终端：输出、输入、结果自上而下紧贴 */
.pg-term {
  border-radius: 12px; overflow: hidden; border: 1px solid #cddcd2; background: #fff;
  box-shadow: 0 4px 14px rgba(10, 32, 22, 0.05);
}
.pg-term-bar {
  display: flex; justify-content: space-between; align-items: center;
  padding: 9px 14px; background: #eaf5ee; color: #0d4c30;
  font-size: 13px; font-weight: 700; border-bottom: 1px solid #cfe4d6;
}
.pg-dots { display: inline-flex; gap: 5px; margin-right: 10px; vertical-align: middle; }
.pg-dots i { width: 8px; height: 8px; border-radius: 50%; background: #dfbd69; }
.pg-dots i:first-child { background: #d97c6c; }
.pg-dots i:last-child { background: #68be82; }
.pg-term-bar span { font-weight: 500; font-size: 12px; color: #4f6b5b; }
.pg-out {
  margin: 0; height: 320px; overflow: auto; box-sizing: border-box;
  padding: 14px 16px; background: #0d1a15; color: #d9f2e3;
  font-family: "Cascadia Code", "JetBrains Mono", Consolas, "Courier New", monospace;
  font-size: 13.5px; line-height: 1.65; white-space: pre-wrap; word-break: break-word;
}
.pg-queue-box { padding: 11px 14px 13px; background: #f7fbf8; border-top: 1px solid #dde9e0; }
.pg-queue-label { margin-bottom: 6px !important; }
.pg-queue-tags { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; min-height: 24px; margin-bottom: 8px; font-size: 12px; color: #768a7e; }
.pg-chip {
  display: inline-flex; align-items: center; gap: 4px; padding: 2px 9px;
  background: #e3f2e8; color: #17563a; border-radius: 999px;
  font-family: "Cascadia Code", Consolas, monospace; font-size: 12px;
}
.pg-chip b { cursor: pointer; font-weight: 700; color: #6b7f72; margin-left: 3px; }
.pg-queue-row { display: flex; gap: 7px; }
.pg-queue-input {
  flex: 1; min-width: 0; padding: 8px 11px; border-radius: 8px; border: 1px solid #c4d8cb;
  font-family: "Cascadia Code", Consolas, monospace; font-size: 13px; background: #fff;
}
.pg-queue-input:focus { outline: 2px solid #4ba872; outline-offset: 0; }
.pg-queue-hint { margin-top: 8px; font-size: 11.5px; color: #71857a; line-height: 1.5; }
.pg-err-box {
  margin-top: 12px; padding: 12px 14px; border-radius: 10px;
  background: #fff5f3; border: 1px solid #f2cbc5; border-left: 3px solid #d95a4b; color: #7a1c14;
}
.pg-err-text {
  margin-top: 6px; font-family: "Cascadia Code", Consolas, "Courier New", monospace;
  font-size: 12.5px; line-height: 1.6;
}
.pg-err-code { white-space: pre; overflow-x: auto; }
.pg-err-line { white-space: pre-wrap; overflow-wrap: anywhere; min-height: 1em; }
.pg-ok-box {
  margin-top: 12px; padding: 10px 14px; border-radius: 10px;
  background: #edf8f0; border: 1px solid #bfe3c9; border-left: 3px solid #2eb872; color: #1b5e37; font-size: 13.5px;
}
[hidden] { display: none !important; }
@media (max-width: 600px) {
  .pg-card { padding: 12px; }
  .pg-editor { height: 380px; font-size: 12.5px; }
  .pg-out { height: 240px; font-size: 12.5px; }
  .pg-status { margin-left: 0; }
}
</style>

<div class="pg-intro">
  <h1>在线演练场 <span class="pg-badge">浏览器本地运行 · 代码不上传</span></h1>
  <p>不用安装任何东西，直接在浏览器里写芽语言（Ya）；编译与运行都在你自己的浏览器里完成。</p>
</div>

<div class="pg-card">
  <div class="pg-toolbar">
    <select id="pg-examples" aria-label="选择示例"></select>
    <button type="button" class="pg-btn pg-primary" id="pg-run">▶ 运行</button>
    <button type="button" class="pg-btn" id="pg-check">✓ 检查类型</button>
    <button type="button" class="pg-btn" id="pg-fmt">格式化</button>
    <button type="button" class="pg-btn" id="pg-share">复制分享链接</button>
    <span class="pg-status" id="pg-status">就绪：点击「运行」开始</span>
  </div>
  <div class="pg-grid">
    <div>
      <div class="pg-label">代码（main.ya） <span>Tab 缩进 · Ctrl/Cmd + Enter 运行</span></div>
      <textarea id="pg-editor" class="pg-editor" spellcheck="false" autocapitalize="off" autocomplete="off"></textarea>
    </div>
    <div>
      <div class="pg-term">
        <div class="pg-term-bar"><span class="pg-dots"><i></i><i></i><i></i></span>运行终端 <span id="pg-term-state">空闲</span></div>
        <pre id="pg-output" class="pg-out">点击「▶ 运行」或按 Ctrl/Cmd + Enter 开始。</pre>
        <div class="pg-queue-box">
          <div class="pg-label pg-queue-label">输入给程序的内容 <span>按回车加入队列，也可粘贴多行</span></div>
          <div class="pg-queue-tags" id="pg-queue-tags">队列为空：程序遇到 input() 时会弹出输入框请你现场输入</div>
          <div class="pg-queue-row">
            <input id="pg-queue-input" class="pg-queue-input" type="text" placeholder="输入一行后按回车（例如：100 或 15）" spellcheck="false" autocomplete="off">
            <button type="button" class="pg-btn pg-btn-sm" id="pg-enqueue">添加</button>
            <button type="button" class="pg-btn pg-btn-sm" id="pg-clear-queue">清空队列</button>
          </div>
          <div class="pg-queue-hint">
            程序优先按顺序消费队列；队列用完后会弹窗询问，输入的值会回显在上方终端里。想提前准备多行输入，可直接粘贴含换行的文本，会自动拆成多行加入队列。
          </div>
        </div>
      </div>
      <div id="pg-err" class="pg-err-box" hidden><strong id="pg-err-title">编译报错</strong><div id="pg-err-text" class="pg-err-text"></div></div>
      <div id="pg-ok" class="pg-ok-box" hidden></div>
    </div>
  </div>
</div>

<script id="pg-data" type="application/json">/*__PAYLOAD__*/null</script>
<script>
(() => {
  "use strict";
  const DATA = JSON.parse(document.getElementById("pg-data").textContent);
  const editor = document.getElementById("pg-editor");
  const outEl = document.getElementById("pg-output");
  const termState = document.getElementById("pg-term-state");
  const errBox = document.getElementById("pg-err");
  const errTitle = document.getElementById("pg-err-title");
  const errText = document.getElementById("pg-err-text");
  const okBox = document.getElementById("pg-ok");
  const statusEl = document.getElementById("pg-status");
  const select = document.getElementById("pg-examples");
  const queueInput = document.getElementById("pg-queue-input");
  const queueTags = document.getElementById("pg-queue-tags");
  const buttons = ["pg-run", "pg-check", "pg-fmt", "pg-share"].map((id) => document.getElementById(id));

  let inputQueue = [];

  for (const ex of DATA.examples) {
    const opt = document.createElement("option");
    opt.value = ex.id;
    opt.textContent = ex.label;
    select.appendChild(opt);
  }

  function setStatus(text, isErr = false) {
    statusEl.textContent = text;
    statusEl.classList.toggle("pg-err", isErr);
  }

  function setBusy(busy) {
    for (const b of buttons) b.disabled = busy;
  }

  function renderQueue() {
    queueTags.textContent = "";
    if (inputQueue.length === 0) {
      queueTags.textContent = "队列为空：程序遇到 input() 时会弹出输入框请你现场输入";
      return;
    }
    const label = document.createElement("span");
    label.textContent = "待消费队列：";
    queueTags.appendChild(label);
    inputQueue.forEach((item, idx) => {
      const chip = document.createElement("span");
      chip.className = "pg-chip";
      chip.textContent = item === "" ? "(空行)" : item;
      const close = document.createElement("b");
      close.textContent = "×";
      close.title = "移除这一行";
      close.addEventListener("click", () => {
        inputQueue.splice(idx, 1);
        renderQueue();
      });
      chip.appendChild(close);
      queueTags.appendChild(chip);
    });
  }

  function enqueueText(raw) {
    const normalized = raw.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    const parts = normalized.split("\n");
    if (parts.length > 1 && parts[parts.length - 1] === "") parts.pop();
    for (const p of parts) inputQueue.push(p);
    queueInput.value = "";
    renderQueue();
  }

  document.getElementById("pg-enqueue").addEventListener("click", () => {
    if (queueInput.value !== "") enqueueText(queueInput.value);
    queueInput.focus();
  });
  document.getElementById("pg-clear-queue").addEventListener("click", () => {
    inputQueue = [];
    renderQueue();
    queueInput.focus();
  });
  queueInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      enqueueText(queueInput.value);
    }
  });
  queueInput.addEventListener("paste", (ev) => {
    const text = (ev.clipboardData || window.clipboardData).getData("text");
    if (text && /[\r\n]/.test(text)) {
      ev.preventDefault();
      enqueueText(text);
    }
  });

  function renderDiagnostic(text) {
    // 代码行与 ^ 指示行组合为等宽不折行块保证对齐；标题与「提示」段落自动换行避免横向截断。
    errText.textContent = "";
    let codeBlock = null;
    for (const line of text.split("\n")) {
      const isCode = /^\s*\d+\s*\|/.test(line) || /^\s*\|.*\^/.test(line);
      if (isCode) {
        if (!codeBlock) {
          codeBlock = document.createElement("div");
          codeBlock.className = "pg-err-code";
          errText.appendChild(codeBlock);
        }
        const div = document.createElement("div");
        div.textContent = line || " ";
        codeBlock.appendChild(div);
      } else {
        codeBlock = null;
        const div = document.createElement("div");
        div.className = "pg-err-line";
        div.textContent = line || " ";
        errText.appendChild(div);
      }
    }
  }

  function showResult(res) {
    errBox.hidden = true;
    okBox.hidden = true;
    if (res.stderr) {
      outEl.textContent = res.stdout || (res.stage === "compile" ? "（编译未通过，程序未运行）" : "（程序没有产生标准输出）");
      errTitle.textContent = res.stage === "compile" ? "编译未通过（运行前已拦下）" : "运行出错";
      renderDiagnostic(res.stderr);
      errBox.hidden = false;
    } else {
      outEl.textContent = res.stdout || "（程序正常结束，没有打印内容）";
      okBox.textContent = res.stage === "check" ? "类型检查通过：没有发现编译期错误。" : "运行成功（退出码 0）。";
      okBox.hidden = false;
    }
    outEl.scrollTop = outEl.scrollHeight;
  }

  async function encodeHashCode(text) {
    if (typeof CompressionStream === "function") {
      const cs = new CompressionStream("deflate-raw");
      const stream = new Blob([text]).stream().pipeThrough(cs);
      const buf = new Uint8Array(await new Response(stream).arrayBuffer());
      let binary = "";
      for (const b of buf) binary += String.fromCharCode(b);
      return "#z=" + btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    }
    return "#raw=" + encodeURIComponent(text);
  }

  async function decodeHashCode(hash) {
    if (hash.startsWith("#raw=")) return decodeURIComponent(hash.slice(5));
    if (hash.startsWith("#z=")) {
      let b64 = hash.slice(3).replace(/-/g, "+").replace(/_/g, "/");
      while (b64.length % 4) b64 += "=";
      const bin = atob(b64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      if (typeof DecompressionStream !== "function") return null;
      const ds = new DecompressionStream("deflate-raw");
      const stream = new Blob([bytes]).stream().pipeThrough(ds);
      return await new Response(stream).text();
    }
    return null;
  }

  async function initFromLocation() {
    const shared = await decodeHashCode(location.hash || "").catch(() => null);
    if (shared) {
      editor.value = shared;
      return;
    }
    editor.value = DATA.examples[0].code;
  }

  select.addEventListener("change", () => {
    const ex = DATA.examples.find((x) => x.id === select.value);
    if (!ex) return;
    editor.value = ex.code;
    inputQueue = [];
    renderQueue();
    errBox.hidden = true;
    okBox.hidden = true;
    termState.textContent = "空闲";
    outEl.textContent = "已载入示例「" + ex.label + "」，点击「▶ 运行」查看结果。";
  });

  editor.addEventListener("keydown", (ev) => {
    if (ev.key === "Tab") {
      ev.preventDefault();
      const start = editor.selectionStart, end = editor.selectionEnd;
      editor.value = editor.value.slice(0, start) + "    " + editor.value.slice(end);
      editor.selectionStart = editor.selectionEnd = start + 4;
    } else if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) {
      ev.preventDefault();
      runAction("run");
    }
  });

  let pyodide = null;
  let envPromise = null;

  function loadScriptOnce(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = src;
      s.onload = () => resolve();
      s.onerror = () => reject(new Error("无法从 CDN 下载 Pyodide 脚本（请检查网络后重试）"));
      document.head.appendChild(s);
    });
  }

  async function bootstrapPython(py) {
    py.globals.set("__YA_PY_FILES_JSON", JSON.stringify(DATA.pyFiles));
    py.globals.set("__YA_STDLIB_JSON", JSON.stringify(DATA.stdlibFiles));
    await py.runPythonAsync(`
import json as _json
__YA_PY_FILES__ = _json.loads(__YA_PY_FILES_JSON)
__YA_STDLIB_FILES__ = _json.loads(__YA_STDLIB_JSON)
` + BOOTSTRAP_PY_TEXT);
  }

  const BOOTSTRAP_PY_TEXT = BOOTSTRAP_PLACEHOLDER;

  function ensureEnv() {
    if (!envPromise) {
      envPromise = (async () => {
        termState.textContent = "加载环境中";
        setStatus("正在下载 Python 运行环境（仅首次较慢）…");
        const qpBase = new URLSearchParams(window.location.search).get("pyodide_base");
        const baseOverride = qpBase ? qpBase.replace(/\/+$/, "") + "/" : null;
        const scriptUrl = baseOverride ? baseOverride + "pyodide.js" : DATA.pyodideScript;
        const indexUrl = baseOverride ? baseOverride : DATA.pyodideIndex;
        await loadScriptOnce(scriptUrl);
        setStatus("正在启动 WebAssembly Python…");
        pyodide = await window.loadPyodide({ indexURL: indexUrl });
        setStatus("正在装载芽语言编译器与六个标准库模块…");
        await bootstrapPython(pyodide);
        termState.textContent = "环境就绪";
        setStatus("环境就绪 · 编译与运行均在本地浏览器完成");
      })().catch((err) => {
        envPromise = null;
        termState.textContent = "加载失败";
        setStatus("环境加载失败：" + (err && err.message ? err.message : String(err))
          + "（如访问默认 CDN 较慢，可让站点维护者配置 Pyodide 镜像，或在网址后加 ?pyodide_base=镜像根目录/ ）", true);
        throw err;
      });
    }
    return envPromise;
  }

  function askUserInput(message) {
    termState.textContent = "等待你在弹窗中输入…";
    setStatus("等待输入：" + message.split("\n").slice(-1)[0]);
    const value = window.prompt(message || "请输入：", "");
    // 用含 NUL 的哨兵字符串传递「取消」，避免 JS null 经 Pyodide 转换产生歧义。
    return value === null ? "\u0000__ya_cancel__" : value;
  }

  async function runAction(kind) {
    setBusy(true);
    try {
      await ensureEnv();
      setStatus(kind === "run" ? "正在编译并运行…" : "正在做类型检查…");
      termState.textContent = "运行中";
      errBox.hidden = true;
      okBox.hidden = true;
      await new Promise((r) => setTimeout(r, 20));
      pyodide.globals.set("__ya_code", editor.value);
      pyodide.globals.set("__ya_stdin", inputQueue.join("\n"));
      pyodide.globals.set("__ya_ask_input", askUserInput);
      if (kind === "fmt") {
        const res = JSON.parse(pyodide.runPython(`
import json as _json
from ya.playground import format_code as _fmt
_json.dumps(_fmt(__ya_code), ensure_ascii=False)
`));
        editor.value = res.formatted;
        termState.textContent = "空闲";
        setStatus(res.changed ? "已按官方风格格式化当前代码" : "代码已经符合格式规范，无需改动");
        return;
      }
      const fnName = kind === "check" ? "check_source" : "run_source";
      const callArgs = kind === "check"
        ? '__ya_code, workdir="/ya-playground"'
        : '__ya_code, __ya_stdin, workdir="/ya-playground", ask_input=__ya_ask_input, echo_input=True';
      const res = JSON.parse(pyodide.runPython(`
import json as _json
from ya.playground import ${fnName} as _f
_json.dumps(_f(${callArgs}), ensure_ascii=False)
`));
      showResult(res);
      termState.textContent = res.ok ? "已完成" : (res.stage === "compile" ? "编译未通过" : "运行出错");
      setStatus(res.ok ? (kind === "check" ? "类型检查通过" : "运行完成 · 环境已就绪，再点运行秒出结果") : (res.stage === "compile" ? "编译报错 · 看看下方「提示」怎么改" : "运行出错 · 看看下方报错提示"), !res.ok);
    } catch (err) {
      termState.textContent = "中断";
      const msg = err && err.message ? err.message : String(err);
      setStatus("运行中断：" + msg, true);
      okBox.hidden = true;
      errTitle.textContent = "运行中断";
      renderDiagnostic(msg);
      errBox.hidden = false;
    } finally {
      setBusy(false);
    }
  }

  document.getElementById("pg-run").addEventListener("click", () => runAction("run"));
  document.getElementById("pg-check").addEventListener("click", () => runAction("check"));
  document.getElementById("pg-fmt").addEventListener("click", () => runAction("fmt"));
  document.getElementById("pg-share").addEventListener("click", async () => {
    const hash = await encodeHashCode(editor.value);
    const url = location.origin === "null"
      ? location.href.split("#")[0] + hash
      : location.origin + location.pathname + hash;
    history.replaceState(null, "", "#" + hash.slice(1));
    try {
      await navigator.clipboard.writeText(url);
      setStatus("分享链接已复制到剪贴板（链接里包含当前代码，无需后端存储）");
    } catch (_) {
      setStatus("已把代码写入浏览器地址栏 hash，直接复制地址栏网址即可分享");
    }
  });

  initFromLocation();
})();
</script>
"""
