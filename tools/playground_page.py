"""在线演练场页面生成器（v0.6）。

由 tools/build_site.py 调用，把 src/ya/*.py、stdlib/*.ya 与精选示例
内嵌为 JSON 数据，页面在浏览器中通过 Pyodide（WASM CPython）执行
src/ya/playground.py，与本地 `ya run` 行为一致。
"""

from __future__ import annotations

import json
from pathlib import Path

# 固定 Pyodide 版本，保证可复现（文件已核实存在于 jsDelivr npm 包中）
PYODIDE_VERSION = "314.0.8"
PYODIDE_BASE = f"https://cdn.jsdelivr.net/npm/pyodide@{PYODIDE_VERSION}"

_EXAMPLE_SPECS = [
    ("hello", "01 · 你好世界", "01_hello.ya", ""),
    ("factorial", "02 · 阶乘与函数", "02_factorial.ya", ""),
    ("shapes", "05 · 枚举与 match", "05_shapes.ya", ""),
    ("list", "07 · 列表与循环", "07_list_fruit.ya", ""),
    ("mixed", "10 · 中文标识符混用", "10_mixed_names.ya", ""),
    ("tip", "12 · 小费计算器（弹窗交互输入）", "12_tip_calc.ya", ""),
]

_ERROR_DEMO = '''# 故意写错：让编译器用中文告诉你怎么改
fn main() {
    let price = "十二元"
    let total = price + 1
    print(total)
}
'''


def build_payload(root: Path) -> dict:
    py_files: dict[str, str] = {}
    for p in sorted((root / "src" / "ya").glob("*.py")):
        py_files[f"src/ya/{p.name}"] = p.read_text(encoding="utf-8")

    stdlib_files: dict[str, str] = {}
    for p in sorted((root / "stdlib").glob("*.ya")):
        stdlib_files[f"stdlib/{p.name}"] = p.read_text(encoding="utf-8")

    examples = []
    for ex_id, label, filename, stdin in _EXAMPLE_SPECS:
        examples.append({
            "id": ex_id, "label": label,
            "code": (root / "examples" / filename).read_text(encoding="utf-8"),
            "stdin": stdin,
        })
    examples.append({
        "id": "error-demo", "label": "★ 看中文报错长什么样", "code": _ERROR_DEMO, "stdin": "",
    })
    return {
        "pyFiles": py_files,
        "stdlibFiles": stdlib_files,
        "examples": examples,
        "pyodideScript": f"{PYODIDE_BASE}/pyodide.js",
        "pyodideIndex": f"{PYODIDE_BASE}/",
    }


def render_playground_body(root: Path) -> str:
    data_json = json.dumps(build_payload(root), ensure_ascii=False).replace("</", "<\\/")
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
.pg-intro { margin: 4px 0 18px; }
.pg-intro h1 { margin: 0 0 6px; font-size: 26px; color: var(--green-dark, #124a2f); }
.pg-intro p { margin: 6px 0; color: var(--muted, #5a6f62); }
.pg-card {
  background: #fff; border: 1px solid #d7e6dc; border-radius: 14px;
  padding: 16px 18px; margin-bottom: 16px;
  box-shadow: 0 8px 24px rgba(20, 87, 55, 0.06);
}
.pg-toolbar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }
.pg-toolbar select {
  padding: 8px 12px; border-radius: 8px; border: 1px solid #c4d8cb;
  background: #f6faf7; font-size: 14px; color: #1d2b22; max-width: 100%;
}
.pg-btn {
  appearance: none; border: 1px solid #c4d8cb; background: #f6faf7; color: #1d2b22;
  padding: 8px 14px; border-radius: 8px; font-size: 14px; cursor: pointer;
  font-family: inherit; transition: background .15s, border-color .15s;
}
.pg-btn:hover:not(:disabled) { background: #e8f4ec; border-color: #9ec7ab; }
.pg-btn:disabled { opacity: .6; cursor: wait; }
.pg-btn.pg-primary { background: #1f7a4c; border-color: #1f7a4c; color: #fff; font-weight: 600; }
.pg-btn.pg-primary:hover:not(:disabled) { background: #17653d; }
.pg-status { font-size: 13px; color: #5a6f62; margin-left: auto; }
.pg-status.pg-err { color: #b3261e; }
.pg-grid { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 16px; align-items: start; }
@media (max-width: 980px) { .pg-grid { grid-template-columns: 1fr; } }
.pg-label { display: flex; justify-content: space-between; align-items: baseline; font-size: 14px; font-weight: 600; margin-bottom: 8px; color: #124a2f; }
.pg-label span { font-weight: 400; font-size: 12px; color: #6b7f72; }
.pg-editor {
  width: 100%; min-height: 420px; resize: vertical;
  padding: 14px 16px; border-radius: 10px; border: 1px solid #c4d8cb;
  background: #0f1f17; color: #e6f6ec; caret-color: #7ee2a8;
  font-family: "Cascadia Code", Consolas, "Courier New", monospace;
  font-size: 14px; line-height: 1.65; tab-size: 4; white-space: pre; overflow: auto;
}
.pg-editor:focus { outline: 2px solid #4ba872; outline-offset: 1px; }
.pg-stdin {
  width: 100%; min-height: 76px; margin-top: 12px; resize: vertical;
  padding: 10px 12px; border-radius: 8px; border: 1px solid #c4d8cb;
  font-family: "Cascadia Code", Consolas, monospace; font-size: 13px; line-height: 1.5;
}
.pg-out {
  margin: 0; min-height: 220px; max-height: 520px; overflow: auto;
  padding: 14px 16px; border-radius: 10px;
  background: #0f1f17; color: #d9f2e3;
  font-family: "Cascadia Code", Consolas, "Courier New", monospace;
  font-size: 14px; line-height: 1.6; white-space: pre-wrap; word-break: break-word;
}
.pg-err-box {
  margin-top: 12px; padding: 12px 14px; border-radius: 10px;
  background: #fff4f2; border: 1px solid #f1c2bc; color: #7a1c14;
}
.pg-err-box pre {
  margin: 4px 0 0; font-family: "Cascadia Code", Consolas, monospace;
  font-size: 13px; line-height: 1.6; white-space: pre-wrap; word-break: break-word;
}
.pg-ok-box {
  margin-top: 12px; padding: 10px 14px; border-radius: 10px;
  background: #edf8f0; border: 1px solid #bfe3c9; color: #1b5e37; font-size: 14px;
}
[hidden] { display: none !important; }
.pg-tips { font-size: 13px; color: #5a6f62; line-height: 1.7; margin-top: 12px; }
.pg-tips code { background: #f0f6f2; padding: 1px 5px; border-radius: 4px; }
</style>

<div class="pg-intro">
  <h1>在线演练场</h1>
  <p>不用安装任何东西，直接在浏览器里写芽语言（Ya）。所有编译与运行都在你自己的浏览器里完成，代码不会上传到服务器。</p>
</div>

<div class="pg-card">
  <div class="pg-toolbar">
    <select id="pg-examples" aria-label="选择示例"></select>
    <button type="button" class="pg-btn pg-primary" id="pg-run">▶ 运行</button>
    <button type="button" class="pg-btn" id="pg-check">✓ 检查类型</button>
    <button type="button" class="pg-btn" id="pg-fmt">格式化</button>
    <button type="button" class="pg-btn" id="pg-share">复制分享链接</button>
    <span class="pg-status" id="pg-status">就绪：点击「运行」开始（首次会加载一次 Python 运行环境）</span>
  </div>
  <div class="pg-grid">
    <div>
      <div class="pg-label">main.ya <span>Tab 缩进 · Ctrl/Cmd + Enter 运行</span></div>
      <textarea id="pg-editor" class="pg-editor" spellcheck="false" autocapitalize="off" autocomplete="off"></textarea>
      <div class="pg-label" style="margin-top:12px">预填输入（可选） <span>默认留空即可：input() 会弹出输入框让你现场输入</span></div>
      <textarea id="pg-stdin" class="pg-stdin" placeholder="留空：每次 input() 弹窗询问（推荐体验交互过程）&#10;填写：优先按行读取此处内容，用完后继续弹窗" spellcheck="false"></textarea>
      <div class="pg-tips">
        小贴士：程序调用 <code>input()</code> 时会弹出浏览器输入框，弹窗里会显示当前提示文字，你输入的值会回显在右侧输出记录中；点击弹窗「取消」表示输入结束（<code>E0704</code>）。若想免弹窗一次跑完，可在上方提前按行填好输入。
      </div>
    </div>
    <div>
      <div class="pg-label">运行输出 <span id="pg-output-meta"></span></div>
      <pre id="pg-output" class="pg-out">点击「▶ 运行」或按 Ctrl/Cmd + Enter 查看结果。</pre>
      <div id="pg-err" class="pg-err-box" hidden><strong id="pg-err-title">编译报错</strong><pre id="pg-err-text"></pre></div>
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
  const stdinBox = document.getElementById("pg-stdin");
  const outEl = document.getElementById("pg-output");
  const outMeta = document.getElementById("pg-output-meta");
  const errBox = document.getElementById("pg-err");
  const errTitle = document.getElementById("pg-err-title");
  const errText = document.getElementById("pg-err-text");
  const okBox = document.getElementById("pg-ok");
  const statusEl = document.getElementById("pg-status");
  const select = document.getElementById("pg-examples");
  const buttons = ["pg-run", "pg-check", "pg-fmt", "pg-share"].map((id) => document.getElementById(id));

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

  function showResult(res) {
    errBox.hidden = true;
    okBox.hidden = true;
    if (res.stderr) {
      outMeta.textContent = res.stdout ? "（报错前已产生的输出见上方）" : "";
      outEl.textContent = res.stdout || "（程序没有产生标准输出）";
      errTitle.textContent = res.stage === "compile" ? "编译未通过（运行前已拦下）" : "运行出错";
      errText.textContent = res.stderr;
      errBox.hidden = false;
    } else {
      outMeta.textContent = "";
      outEl.textContent = res.stdout || "（程序正常结束，没有打印内容）";
      okBox.textContent = res.stage === "check" ? "类型检查通过：没有发现编译期错误。" : "运行成功（退出码 0）。";
      okBox.hidden = false;
    }
  }

  // 压缩分享链接：优先使用 CompressionStream，不支持时退回 URI 编码。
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
      stdinBox.value = "";
      return;
    }
    const first = DATA.examples[0];
    editor.value = first.code;
    stdinBox.value = first.stdin;
  }

  select.addEventListener("change", () => {
    const ex = DATA.examples.find((x) => x.id === select.value);
    if (!ex) return;
    editor.value = ex.code;
    stdinBox.value = ex.stdin;
    errBox.hidden = true;
    okBox.hidden = true;
    outMeta.textContent = "";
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
        setStatus("正在下载 Python 运行环境（仅首次较慢）…");
        await loadScriptOnce(DATA.pyodideScript);
        setStatus("正在启动 WebAssembly Python…");
        pyodide = await window.loadPyodide({ indexURL: DATA.pyodideIndex });
        setStatus("正在装载芽语言编译器与六个标准库模块…");
        await bootstrapPython(pyodide);
        setStatus("环境就绪 · 编译与运行均在本地浏览器完成");
      })().catch((err) => {
        envPromise = null;
        setStatus("环境加载失败：" + (err && err.message ? err.message : String(err)), true);
        throw err;
      });
    }
    return envPromise;
  }

  function askUserInput(message) {
    const value = window.prompt(message || "请输入：", "");
    // 用含 NUL 的哨兵字符串传递「取消」，避免 JS null 经 Pyodide 转换产生歧义。
    return value === null ? "\u0000__ya_cancel__" : value;
  }

  async function runAction(kind) {
    setBusy(true);
    try {
      await ensureEnv();
      setStatus(kind === "run" ? "正在编译并运行…" : "正在做类型检查…");
      await new Promise((r) => setTimeout(r, 20)); // 让状态文字先渲染到屏幕
      pyodide.globals.set("__ya_code", editor.value);
      pyodide.globals.set("__ya_stdin", stdinBox.value);
      pyodide.globals.set("__ya_ask_input", askUserInput);
      if (kind === "fmt") {
        const res = JSON.parse(pyodide.runPython(`
import json as _json
from ya.playground import format_code as _fmt
_json.dumps(_fmt(__ya_code), ensure_ascii=False)
`));
        editor.value = res.formatted;
        setStatus(res.changed ? "已按官方风格格式化当前代码" : "代码已经符合格式规范，无需改动");
        return;
      }
      const fnName = kind === "check" ? "check_source" : "run_source";
      const callArgs = kind === "check"
        ? '__ya_code, workdir="/ya-playground"'
        : '__ya_code, __ya_stdin, workdir="/ya-playground", ask_input=__ya_ask_input';
      const res = JSON.parse(pyodide.runPython(`
import json as _json
from ya.playground import ${fnName} as _f
_json.dumps(_f(${callArgs}), ensure_ascii=False)
`));
      showResult(res);
      setStatus(res.ok ? (kind === "check" ? "类型检查通过" : "运行完成 · 环境已就绪，再点运行秒出结果") : (res.stage === "compile" ? "编译报错 · 看看下方「提示」怎么改" : "运行出错 · 看看下方报错提示"));
    } catch (err) {
      if (pyodide) setStatus("运行中断：" + (err && err.message ? err.message : String(err)), true);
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
