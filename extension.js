// 芽语言 VS Code 扩展客户端（v0.7）
// 零 npm 依赖：直接通过标准输入输出与 `ya lsp`（或 `python -m ya lsp`）通信。
"use strict";

let vscode = null;
try {
  vscode = require("vscode");
} catch (err) {
  if (require.main === module) {
    // 有人直接用 node extension.js 运行本文件时给出中文指引，而不是抛模块找不到堆栈。
    process.stdout.write([
      "芽语言扩展提示：extension.js 是 VS Code 扩展入口，不能直接通过 node 运行。",
      "",
      "正确的使用方式（任选一种）：",
      "  1. 在本仓库按 F5（已内置 .vscode/launch.json）启动「扩展开发宿主」窗口；",
      "  2. 或在终端直接执行（会打开一个已加载扩展的新 VS Code 窗口）：",
      "     code --extensionDevelopmentPath=\"" + __dirname + "\"",
      "  3. 或安装打包好的 .vsix 扩展（安装后日常打开 .ya 文件即可自动生效）。",
      "",
      "如果你只想启动语言服务器供其他编辑器接入，请运行：ya lsp（或 python -m ya lsp）。",
      "",
    ].join("\n"), "utf8");
    process.exit(0);
  }
  throw err;
}
const cp = require("child_process");
const path = require("path");

class LspStdioClient {
  constructor(command, args, env) {
    this.proc = cp.spawn(command, args, { env, stdio: ["pipe", "pipe", "pipe"] });
    this.nextId = 1;
    this.pending = new Map();
    this.handlers = new Map();
    this.buffer = Buffer.alloc(0);
    this.closed = false;

    this.proc.stdout.on("data", (chunk) => this._onData(chunk));
    this.proc.on("exit", () => {
      this.closed = true;
      for (const [, p] of this.pending) {
        p.reject(new Error("芽语言语言服务器进程已退出"));
      }
      this.pending.clear();
    });
  }

  _onData(chunk) {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    for (;;) {
      const headerEnd = this.buffer.indexOf("\r\n\r\n");
      if (headerEnd === -1) return;
      const header = this.buffer.slice(0, headerEnd).toString("ascii");
      const m = /Content-Length:\s*(\d+)/i.exec(header);
      if (!m) {
        this.buffer = this.buffer.slice(headerEnd + 4);
        continue;
      }
      const length = parseInt(m[1], 10);
      if (this.buffer.length < headerEnd + 4 + length) return;
      const body = this.buffer.slice(headerEnd + 4, headerEnd + 4 + length).toString("utf8");
      this.buffer = this.buffer.slice(headerEnd + 4 + length);
      let msg;
      try {
        msg = JSON.parse(body);
      } catch (_) {
        continue;
      }
      if (msg.id !== undefined && (msg.result !== undefined || msg.error !== undefined) && msg.method === undefined) {
        const p = this.pending.get(msg.id);
        if (p) {
          this.pending.delete(msg.id);
          if (msg.error) p.reject(new Error(msg.error.message || "LSP 请求失败"));
          else p.resolve(msg.result);
        }
      } else if (msg.method) {
        const fn = this.handlers.get(msg.method);
        if (fn) fn(msg.params || {});
      }
    }
  }

  onNotification(method, fn) {
    this.handlers.set(method, fn);
  }

  _write(payload) {
    if (this.closed) return;
    const body = Buffer.from(JSON.stringify(payload), "utf8");
    const header = Buffer.from(`Content-Length: ${body.length}\r\n\r\n`, "ascii");
    this.proc.stdin.write(Buffer.concat([header, body]));
  }

  sendRequest(method, params) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this._write({ jsonrpc: "2.0", id, method, params });
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`LSP 请求超时：${method}`));
        }
      }, 15000);
    });
  }

  sendNotification(method, params) {
    this._write({ jsonrpc: "2.0", method, params });
  }

  dispose() {
    if (!this.closed) {
      try {
        this.sendNotification("exit");
      } catch (_) {}
      setTimeout(() => { try { this.proc.kill(); } catch (_) {} }, 300);
    }
  }
}

function createServerProcess(context) {
  const config = vscode.workspace.getConfiguration("ya");
  const custom = config.get("serverCommand", "").trim();
  const env = Object.assign({}, process.env);
  const srcPath = path.join(context.extensionPath, "src");
  env.PYTHONPATH = srcPath + (env.PYTHONPATH ? path.delimiter + env.PYTHONPATH : "");
  env.PYTHONUTF8 = "1";
  env.PYTHONIOENCODING = "utf-8";

  if (custom) {
    return new LspStdioClient(custom, ["lsp"], env);
  }
  // 优先用已安装的 `ya` 命令；找不到则回退到扩展自带的 src/ 下的 Python 模块。
  const probe = cp.spawnSync("ya", ["--version"], { env, stdio: "ignore" });
  if (probe.error || probe.status !== 0) {
    const py = process.platform === "win32" ? "python" : "python3";
    return new LspStdioClient(py, ["-m", "ya", "lsp"], env);
  }
  return new LspStdioClient("ya", ["lsp"], env);
}

function toVsRange(r) {
  return new vscode.Range(
    r.start.line, r.start.character, r.end.line, r.end.character
  );
}

function activate(context) {
  let client = null;
  try {
    client = createServerProcess(context);
  } catch (err) {
    vscode.window.showWarningMessage(`芽语言语言服务器启动失败：${err.message}（语法高亮仍可用）`);
    return;
  }

  const diagnostics = vscode.languages.createDiagnosticCollection("ya");
  context.subscriptions.push(diagnostics);

  client.onNotification("textDocument/publishDiagnostics", (params) => {
    const uri = vscode.Uri.parse(params.uri);
    const items = (params.diagnostics || []).map((d) => {
      const item = new vscode.Diagnostic(toVsRange(d.range), d.message, vscode.DiagnosticSeverity.Error);
      item.code = d.code;
      item.source = d.source || "ya";
      return item;
    });
    diagnostics.set(uri, items);
  });

  const ready = client.sendRequest("initialize", {
    processId: process.pid,
    rootUri: vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length
      ? vscode.workspace.workspaceFolders[0].uri.toString() : null,
    capabilities: {},
    initializationOptions: {},
  }).then(() => {
    client.sendNotification("initialized", {});
    for (const doc of vscode.workspace.textDocuments) {
      if (doc.languageId === "ya") openDoc(doc);
    }
  }).catch((err) => {
    vscode.window.showWarningMessage(`芽语言语言服务器初始化失败：${err.message}`);
  });

  function openDoc(doc) {
    client.sendNotification("textDocument/didOpen", {
      textDocument: { uri: doc.uri.toString(), languageId: "ya", version: doc.version, text: doc.getText() },
    });
  }

  context.subscriptions.push(vscode.workspace.onDidOpenTextDocument((doc) => {
    if (doc.languageId === "ya") openDoc(doc);
  }));
  context.subscriptions.push(vscode.workspace.onDidChangeTextDocument((ev) => {
    if (ev.document.languageId === "ya") {
      client.sendNotification("textDocument/didChange", {
        textDocument: { uri: ev.document.uri.toString(), version: ev.document.version },
        contentChanges: [{ text: ev.document.getText() }],
      });
    }
  }));
  context.subscriptions.push(vscode.workspace.onDidCloseTextDocument((doc) => {
    if (doc.languageId === "ya") {
      diagnostics.delete(doc.uri);
      client.sendNotification("textDocument/didClose", {
        textDocument: { uri: doc.uri.toString() },
      });
    }
  }));

  const selector = { language: "ya", scheme: "*" };
  const toLspPos = (pos) => ({ line: pos.line, character: pos.character });

  context.subscriptions.push(vscode.languages.registerHoverProvider(selector, {
    async provideHover(doc, position) {
      await ready;
      const res = await client.sendRequest("textDocument/hover", {
        textDocument: { uri: doc.uri.toString() }, position: toLspPos(position),
      });
      if (!res || !res.contents) return null;
      const md = new vscode.MarkdownString(res.contents.value || "");
      md.isTrusted = true;
      return new vscode.Hover(md, res.range ? toVsRange(res.range) : undefined);
    },
  }));

  context.subscriptions.push(vscode.languages.registerDefinitionProvider(selector, {
    async provideDefinition(doc, position) {
      await ready;
      const res = await client.sendRequest("textDocument/definition", {
        textDocument: { uri: doc.uri.toString() }, position: toLspPos(position),
      });
      if (!res) return null;
      return new vscode.Location(vscode.Uri.parse(res.uri), toVsRange(res.range));
    },
  }));

  const lspKindMap = {
    2: vscode.CompletionItemKind.Method,
    3: vscode.CompletionItemKind.Function,
    4: vscode.CompletionItemKind.Constructor,
    6: vscode.CompletionItemKind.Variable,
    7: vscode.CompletionItemKind.Class,
    9: vscode.CompletionItemKind.Module,
    14: vscode.CompletionItemKind.Keyword,
  };
  context.subscriptions.push(vscode.languages.registerCompletionItemProvider(selector, {
    async provideCompletionItems(doc, position) {
      await ready;
      const res = await client.sendRequest("textDocument/completion", {
        textDocument: { uri: doc.uri.toString() }, position: toLspPos(position),
      });
      const list = Array.isArray(res) ? res : (res && res.items) || [];
      return list.map((item) => {
        const ci = new vscode.CompletionItem(item.label, lspKindMap[item.kind] || vscode.CompletionItemKind.Text);
        if (item.detail) ci.detail = item.detail;
        return ci;
      });
    },
  }, "."));

  context.subscriptions.push({
    dispose: () => {
      try {
        client.sendRequest("shutdown").finally(() => client.dispose());
      } catch (_) {
        client.dispose();
      }
    },
  });
}

function deactivate() {}

module.exports = { activate, deactivate };
