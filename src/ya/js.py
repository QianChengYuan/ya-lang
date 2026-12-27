"""阶段 6：后端——JavaScript 代码生成（v0.5）。

输入：通过名称解析与类型检查的入口模块（含递归导入的模块）
输出：一个独立的 ES Module（`.mjs`）源码，可直接用 Node 运行，
      也可以内联进 HTML 页面在浏览器里打开。

设计要点（对应 docs/PLAN.md 4.2 与 docs/SCOPE_v0.5.md）：
- Int 用 BigInt 表示，带 64 位范围检查，溢出、除零等运行时错误与求值器一致；
- 所有变量与函数都改名为 `$v1` / `$f1`，避免中文标识符、JS 保留字与作用域冲突；
- `return` 编译为抛出 `__Return` 对象，由函数体 catch，这样表达式里的代码块
  可以用箭头函数 IIFE 实现而不破坏提前返回的语义；
- 运行时错误沿用四段式中文报错，源码片段内嵌在生成文件里；
- Node 端 `input()` 用 `fs.readSync` 按行读取：管道可边写边处理，交互式终端按回车即返回一行；
- 浏览器里 `print` 输出到页面上的 `<pre id="ya-output">`，`input()` 使用 `prompt`，
  并把最近一次输入以来 `print` 的内容放进 prompt 文案、将输入回显到页面。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, Span
from .modules import Module

INT_MIN = -(2 ** 63)
INT_MAX = 2 ** 63 - 1

_RUNTIME = r'''// 由芽语言（Ya）编译器生成的 JavaScript 运行时（v0.5）
const __INT_MIN = -(2n ** 63n);
const __INT_MAX = 2n ** 63n - 1n;
const __SOURCES = /*__SOURCES__*/{};
const __isNode = typeof process !== "undefined" && !!(process.versions && process.versions.node);
const __fs = __isNode ? await import("node:fs") : null;

class __YaFault extends Error {
  constructor(diag) { super(diag.msg); this.diag = diag; }
}
class __Return {
  constructor(value) { this.__yaReturn = true; this.value = value; }
}
class __Break {}
class __Continue {}

function __width(s) {
  let w = 0;
  for (const ch of s) {
    const cp = ch.codePointAt(0);
    const wide = cp >= 0x1100 && (
      cp <= 0x115f || cp === 0x2329 || cp === 0x232a ||
      (cp >= 0x2e80 && cp <= 0xa4cf && cp !== 0x303f) ||
      (cp >= 0xac00 && cp <= 0xd7a3) ||
      (cp >= 0xf900 && cp <= 0xfaff) ||
      (cp >= 0xfe10 && cp <= 0xfe19) ||
      (cp >= 0xfe30 && cp <= 0xfe6f) ||
      (cp >= 0xff00 && cp <= 0xff60) ||
      (cp >= 0xffe0 && cp <= 0xffe6) ||
      (cp >= 0x20000 && cp <= 0x2fffd)
    );
    w += wide ? 2 : 1;
  }
  return w;
}

function __renderFault(d) {
  const src = __SOURCES[d.p] || "";
  const lines = src.length ? src.replace(/\r?\n$/, "").split(/\r?\n/) : [];
  const lineNo = d.l || 1;
  const col = d.c || 1;
  const len = Math.max(1, d.n || 1);
  const gutter = Math.max(2, String(lineNo).length);
  const maxLine = Math.max(1, lines.length);
  const visible = [lineNo - 1, lineNo, lineNo + 1].filter(n => n >= 1 && n <= maxLine).sort((a, b) => a - b);
  const parts = [`错误[${d.code}]  ${d.p}:${d.l}:${d.c}`];
  for (let i = 0; i < visible.length; i++) {
    const n = visible[i];
    if (i > 0 && n > visible[i - 1] + 1) parts.push(`  ${" ".repeat(gutter)} | ⋮`);
    const text = lines[n - 1] || "";
    parts.push(`  ${String(n).padStart(gutter)} | ${text}`.trimEnd());
    if (n === lineNo) {
      const chars = Array.from(text);
      const before = chars.slice(0, Math.max(0, col - 1)).join("");
      const frag = chars.slice(Math.max(0, col - 1), Math.max(0, col - 1) + len).join("");
      parts.push(`  ${" ".repeat(gutter)} | ${" ".repeat(__width(before))}${"^".repeat(Math.max(1, __width(frag)))} ${d.msg}`);
    }
  }
  if (d.hint) parts.push(`\n  提示：${d.hint}`);
  return parts.join("\n");
}

function __fault(code, message, hint, site) {
  throw new __YaFault({
    code, msg: message, hint,
    p: site[0], l: site[1], c: site[2], n: site[3],
  });
}

let __outEl = null;
let __recentPrints = [];
function __emit(line, isErr) {
  if (__isNode) {
    if (isErr) process.stderr.write(line + "\n");
    else process.stdout.write(line + "\n");
    return;
  }
  if (typeof document !== "undefined") {
    if (!__outEl) __outEl = document.getElementById("ya-output");
    if (__outEl) {
      __outEl.textContent += line + "\n";
      if (!isErr) __recentPrints.push(line);
      return;
    }
  }
  if (typeof console !== "undefined") {
    if (isErr) console.error(line);
    else console.log(line);
  }
}

function __formatFloat(v) {
  // 与解释器 ya.eval.format_float 逐字一致：inf/-inf/nan、-0.0、最短往返数字、
  // 十进制指数在 [-4, 16) 内用定点写法（整数值补 .0），否则科学计数法且指数至少两位。
  if (Number.isNaN(v)) return "nan";
  if (!Number.isFinite(v)) return v < 0 ? "-inf" : "inf";
  if (v === 0) return Object.is(v, -0) ? "-0.0" : "0.0";
  const neg = v < 0;
  const m = /^(\d)(?:\.(\d+))?e([+-]\d+)$/.exec(Math.abs(v).toExponential());
  let digits = (m[1] + (m[2] || "")).replace(/0+$/, "") || "0";
  const exp10 = parseInt(m[3], 10);
  let body;
  if (exp10 >= -4 && exp10 < 16) {
    if (exp10 >= digits.length - 1) body = digits + "0".repeat(exp10 - digits.length + 1) + ".0";
    else if (exp10 >= 0) body = digits.slice(0, exp10 + 1) + "." + digits.slice(exp10 + 1);
    else body = "0." + "0".repeat(-exp10 - 1) + digits;
  } else {
    const mant = digits.length > 1 ? digits[0] + "." + digits.slice(1) : digits;
    body = mant + "e" + (exp10 < 0 ? "-" : "+") + String(Math.abs(exp10)).padStart(2, "0");
  }
  return (neg ? "-" : "") + body;
}

function __toText(v, quote) {
  if (v === undefined || v === null) return "无返回值";
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "bigint") return v.toString();
  if (typeof v === "number") return __formatFloat(v);
  if (typeof v === "string") return quote ? `"${v}"` : v;
  if (typeof v === "function") return `<fn ${v.__yaName || "<lambda>"}>`;
  if (Array.isArray(v)) {
    return "[" + v.map((x) => __toText(x, true)).join(", ") + "]";
  }
  if (v instanceof Map) {
    return "{" + Array.from(v.entries()).map(([k, val]) =>
      `${__toText(k, true)}: ${__toText(val, true)}`).join(", ") + "}";
  }
  if (v instanceof Set) {
    return "{" + Array.from(v).map((x) => __toText(x, true)).join(", ") + "}";
  }
  if (v && v.__e === true) {
    if (!v.__f.length) return v.__v;
    return `${v.__v}(${v.__f.map((x) => __toText(x, true)).join(", ")})`;
  }
  if (v && v.__r === true) {
    const keys = Object.keys(v.__f);
    return `${v.__t}(${keys.map((k) => `${k}: ${__toText(v.__f[k], true)}`).join(", ")})`;
  }
  return String(v);
}

function __eq(a, b) {
  if (a === b) return true;
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((x, i) => __eq(x, b[i]));
  }
  if (a instanceof Map && b instanceof Map) {
    if (a.size !== b.size) return false;
    for (const [k, v] of a) {
      if (!b.has(k) || !__eq(v, b.get(k))) return false;
    }
    return true;
  }
  if (a instanceof Set && b instanceof Set) {
    if (a.size !== b.size) return false;
    for (const x of a) if (!b.has(x)) return false;
    return true;
  }
  if (a && b && typeof a === "object" && typeof b === "object") {
    if (a.__e === true && b.__e === true) {
      return a.__t === b.__t && a.__v === b.__v && __eq(a.__f, b.__f);
    }
    if (a.__r === true && b.__r === true) {
      if (a.__t !== b.__t) return false;
      const ka = Object.keys(a.__f), kb = Object.keys(b.__f);
      if (ka.length !== kb.length) return false;
      return ka.every((k) => Object.prototype.hasOwnProperty.call(b.__f, k) && __eq(a.__f[k], b.__f[k]));
    }
  }
  return false;
}

function __enum(t, v, f) { return { __e: true, __t: t, __v: v, __f: f }; }
function __record(t, f) { return { __r: true, __t: t, __f: f }; }
function __ok(v) { return __enum("Result", "Ok", [v]); }
function __err(e) { return __enum("Result", "Err", [e]); }

function __ck(n, what, site) {
  if (n < __INT_MIN || n > __INT_MAX) {
    __fault("E0702", `整数运算溢出：${what}的结果超出了 Int 的范围`,
      "Int 是 64 位有符号整数（约 -9.2e18 到 9.2e18）；缩小数值，或者改用 Float（小数）。", site);
  }
  return n;
}
function __iadd(a, b, site) { return __ck(a + b, "加法", site); }
function __isub(a, b, site) { return __ck(a - b, "减法", site); }
function __imul(a, b, site) { return __ck(a * b, "乘法", site); }
function __ineg(a, site) {
  if (a === __INT_MIN) {
    __fault("E0702", "整数运算溢出：取负的结果超出了 Int 的范围",
      "Int 是 64 位有符号整数（约 -9.2e18 到 9.2e18）；缩小数值，或者改用 Float（小数）。", site);
  }
  return -a;
}
function __idiv(a, b, site) {
  if (b === 0n) {
    __fault("E0701", "除数不能为 0",
      "在做除法前先检查除数是不是 0，例如用 if b == 0 { ... } 单独处理。", site);
  }
  return __ck(a / b, "除法", site);
}
function __imod(a, b, site) {
  if (b === 0n) {
    __fault("E0701", "除数不能为 0，取余也一样", "做取余前先检查除数是不是 0。", site);
  }
  return a % b;
}
function __fdiv(a, b, site) {
  if (b === 0) {
    __fault("E0701", "除数不能为 0",
      "在做除法前先检查除数是不是 0，例如用 if b == 0 { ... } 单独处理。", site);
  }
  return a / b;
}
function __ipow(a, b, site) {
  if (b < 0n) {
    __fault("E0710", `Int 的 ** 指数不能是负数，这里是 ${b}`,
      "负数次幂会得到小数，Int 装不下；把底数改成 Float，例如 2.0 ** -1。", site);
  }
  if (b === 0n) return 1n;
  if (a === 0n) return 0n;
  // 快速幂；与解释器 _int_pow 逐步对齐
  let result = 1n, base = a, e = b;
  while (e > 0n) {
    if (e & 1n) result = __ck(result * base, "乘方", site);
    e >>= 1n;
    if (e > 0n) base = __ck(base * base, "乘方", site);
  }
  return result;
}
function __fpow(a, b, site) {
  if (b === 0 || a === 1) return 1;
  if (a === 0 && b < 0) {
    __fault("E0701", "0 的负数次幂等于除以 0",
      "检查指数是不是负数；0 的正数次幂是 0.0。", site);
  }
  if (a === -1 && !Number.isFinite(b)) return 1;
  if (a < 0 && Number.isFinite(b) && Math.floor(b) !== b) {
    __fault("E0711", `负数 ${__formatFloat(a)} 的非整数次幂（${__formatFloat(b)}）不是实数`,
      "把底数改成正数，或把指数改成整数。", site);
  }
  return Math.pow(a, b);
}
function __band(a, b, site) { return __ck(a & b, "按位与", site); }
function __bor(a, b, site) { return __ck(a | b, "按位或", site); }
function __bxor(a, b, site) { return __ck(a ^ b, "按位异或", site); }
function __ishl(a, b, site) {
  if (b < 0n || b > 63n) {
    __fault("E0712", `左移的位数必须在 0 到 63 之间，这里是 ${b}`,
      "移位位数不能是负数，也不能超过 63（Int 是 64 位有符号整数）。", site);
  }
  return __ck(a << b, "左移", site);
}
function __ishr(a, b, site) {
  if (b < 0n || b > 63n) {
    __fault("E0712", `右移的位数必须在 0 到 63 之间，这里是 ${b}`,
      "移位位数不能是负数，也不能超过 63（Int 是 64 位有符号整数）。", site);
  }
  return a >> b;
}

let __depth = 0;
function __call(fn, site, args) {
  __depth++;
  if (__depth > 1000) {
    __depth--;
    __fault("E0708", "函数调用的层数太深了（超过 1000 层），可能是无限递归",
      "检查递归函数有没有写出会结束的条件；如果确实需要很深，请改写为循环。", site);
  }
  try { return fn(...args); } finally { __depth--; }
}

function __print(args) {
  __emit(args.map((v) => __toText(v, false)).join(" "), false);
  return undefined;
}
function __printErr(args) {
  __emit(args.map((v) => __toText(v, false)).join(" "), true);
  return undefined;
}
function __joinText(parts, sep) {
  // 与解释器 join_text 对齐：元素按文本渲染后一次性拼接（O(n)，不做逐段 +=）。
  return parts.map((v) => (typeof v === "string" ? v : __toText(v, false))).join(sep);
}
class __YaExit {
  constructor(code) { this.__yaExit = true; this.code = code; }
}
function __exit(code) {
  // 不是错误：直接抛出，由入口处捕获并写入 process.exitCode（取低 8 位，与解释器 CLI 一致）。
  throw new __YaExit(code);
}

let __inputBuf = __isNode ? Buffer.alloc(0) : null;
let __inputEof = false;
const __inputChunk = __isNode ? Buffer.alloc(1024) : null;

function __takeLineFromBuf() {
  const idx = __inputBuf.indexOf(10);
  if (idx === -1) return null;
  let line = __inputBuf.subarray(0, idx);
  __inputBuf = __inputBuf.subarray(idx + 1);
  if (line.length > 0 && line[line.length - 1] === 13) line = line.subarray(0, line.length - 1);
  return line.toString("utf8");
}

function __input(site) {
  const eofHint = "确认运行时提供了足够的输入，或者用重定向把输入文件传给 ya run。";
  if (__isNode) {
    // 按字节缓冲读行：管道有数据即返回，交互式终端按回车即返回一行，不等到 EOF。
    for (;;) {
      const cached = __takeLineFromBuf();
      if (cached !== null) return cached;
      if (__inputEof) {
        if (__inputBuf.length > 0) {
          const last = __inputBuf.toString("utf8");
          __inputBuf = Buffer.alloc(0);
          return last;
        }
        __fault("E0704", "程序在等待输入，但输入已经结束了", eofHint, site);
      }
      let n = 0;
      try {
        n = __fs.readSync(0, __inputChunk, 0, __inputChunk.length, null);
      } catch (e) {
        if (e && e.code === "EAGAIN") continue;
        n = 0;
      }
      if (n <= 0) __inputEof = true;
      else __inputBuf = Buffer.concat([__inputBuf, __inputChunk.subarray(0, n)]);
    }
  }
  const message = __recentPrints.length ? __recentPrints.join("\n") : "请输入：";
  __recentPrints = [];
  let value = null;
  if (typeof globalThis.prompt === "function") value = globalThis.prompt(message);
  if (value === null) {
    __fault("E0704", "程序在等待输入，但输入已经结束了", eofHint, site);
  }
  const text = String(value);
  // 同步执行时 DOM 只在 main 返回后统一渲染，回显输入让用户在页面里看到完整交互记录。
  if (typeof document !== "undefined") {
    if (!__outEl) __outEl = document.getElementById("ya-output");
    if (__outEl) __outEl.textContent += text + "\n";
  }
  return text;
}

function __readFile(path) {
  if (!__isNode) return __err("浏览器里不能直接读写本地文件");
  try {
    if (!__fs.existsSync(path) || !__fs.statSync(path).isFile()) return __err(`找不到文件：${path}`);
    return __ok(__fs.readFileSync(path, "utf8"));
  } catch (e) {
    const msg = e && e.message ? e.message : String(e);
    return __err(`读文件失败：${msg}`);
  }
}
function __writeFile(path, content) {
  if (!__isNode) return __err("浏览器里不能直接读写本地文件");
  try {
    __fs.writeFileSync(path, content, "utf8");
    return __ok(true);
  } catch (e) {
    const msg = e && e.message ? e.message : String(e);
    return __err(`写文件失败：${msg}`);
  }
}
function __appendFile(path, content) {
  if (!__isNode) return __err("浏览器里不能直接读写本地文件");
  try {
    __fs.appendFileSync(path, content, "utf8");
    return __ok(true);
  } catch (e) {
    const msg = e && e.message ? e.message : String(e);
    return __err(`追加文件失败：${msg}`);
  }
}
function __envGet(name) {
  if (!__isNode) return __enum("Option", "None", []);
  const found = process.env[name];
  return found === undefined ? __enum("Option", "None", []) : __enum("Option", "Some", [found]);
}
function __random() { return Math.random(); }
function __abort(message, site) {
  __fault("E0706", `断言失败：${message}`,
    "检查断言条件或输入数据；assert_* 失败说明程序没有满足预期。", site);
}

function __strChars(s) { return Array.from(s); }
function __strLen(s) { return BigInt(__strChars(s).length); }
function __strAt(s, i, site) {
  const cs = __strChars(s);
  if (i < 0n || i >= BigInt(cs.length)) {
    __fault("E0707", `文本下标 ${i} 越界了，文本一共有 ${cs.length} 个字符（下标 0 到 ${cs.length - 1}）`,
      "检查下标范围，或用 len() 先确认文本长度。", site);
  }
  return cs[Number(i)];
}
function __strSlice(s, start, end, site) {
  const cs = __strChars(s);
  if (start < 0n || end > BigInt(cs.length) || start > end) {
    __fault("E0707", `文本截取范围 ${start}..${end} 超出了长度 ${cs.length} 的文本`,
      "确保 0 <= 起点 <= 终点 <= 文本.len()。", site);
  }
  return cs.slice(Number(start), Number(end)).join("");
}
function __strFind(s, target) {
  const cs = __strChars(s);
  const sub = __strChars(target);
  if (sub.length === 0) return __enum("Option", "Some", [0n]);
  for (let i = 0; i + sub.length <= cs.length; i++) {
    let ok = true;
    for (let j = 0; j < sub.length; j++) {
      if (cs[i + j] !== sub[j]) { ok = false; break; }
    }
    if (ok) return __enum("Option", "Some", [BigInt(i)]);
  }
  return __enum("Option", "None", []);
}
function __strContains(a, b) { return a.includes(b); }
function __strStartsWith(a, b) { return a.startsWith(b); }
function __strEndsWith(a, b) { return a.endsWith(b); }
function __strReplace(s, from, to) {
  if (from === "") {
    const cs = __strChars(s);
    if (cs.length === 0) return to;
    return to + cs.join(to) + to;
  }
  return s.split(from).join(to);
}
function __strSplit(s, sep, site) {
  if (sep === "") {
    __fault("E0707", "切分文本时分隔符不能是空文本",
      '写一个非空分隔符，例如 "a,b".split(",")。', site);
  }
  return s.split(sep);
}
function __strTrim(s) { return s.trim(); }
function __strCmp(a, b) {
  const ca = __strChars(a), cb = __strChars(b);
  const n = Math.min(ca.length, cb.length);
  for (let i = 0; i < n; i++) {
    const x = ca[i].codePointAt(0), y = cb[i].codePointAt(0);
    if (x !== y) return x < y ? -1 : 1;
  }
  return ca.length === cb.length ? 0 : (ca.length < cb.length ? -1 : 1);
}
function __strToInt(s, site) {
  const text = s.trim();
  const sign = text.startsWith("-") ? -1n : 1n;
  const body = (text.startsWith("+") || text.startsWith("-")) ? text.slice(1) : text;
  if (body.length === 0 || !/^[0-9]+$/.test(body)) {
    __fault("E0703", `没法把文本「${s}」转成整数 Int`,
      '确认文本里写的是一个整数，例如 "42".to_int()；带小数点或字母都转不了。', site);
  }
  const value = sign * BigInt(body);
  if (value < __INT_MIN || value > __INT_MAX) {
    __fault("E0703", `文本「${s}」超出了 Int 的范围`, "Int 是 64 位有符号整数，换一个小一点的数。", site);
  }
  return value;
}
function __strToFloat(s, site) {
  const text = s.trim();
  if (!/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(text)) {
    __fault("E0703", `没法把文本「${s}」转成小数 Float`,
      '确认文本里写的是一个数，例如 "3.14".to_float()；空文本和带字母的文本都转不了。', site);
  }
  return Number(text);
}
function __intToFloat(n) { return Number(n); }
function __floatToInt(x, site) {
  if (!Number.isFinite(x)) {
    __fault("E0709", "无穷大或 NaN 不能转成整数 Int",
      "先确认小数是有限值（不是 inf、-inf 或 nan），再转成 Int。", site);
  }
  return BigInt(Math.trunc(x));
}

function __listLen(a) { return BigInt(a.length); }
function __listGet(a, i, site) {
  if (i < 0n || i >= BigInt(a.length)) {
    __fault("E0705", `列表下标 ${i} 越界了，列表一共有 ${a.length} 个元素（下标 0 到 ${a.length - 1}）`,
      "检查下标范围，或用 len() 先确认列表长度。", site);
  }
  return a[Number(i)];
}
function __listPush(a, v) { a.push(v); return undefined; }
function __listCheckIndex(a, i, site) {
  if (i < 0n || i >= BigInt(a.length)) {
    __fault("E0705", `列表下标 ${i} 越界了，列表一共有 ${a.length} 个元素（下标 0 到 ${a.length - 1}）`,
      "检查下标范围，或用 len() 先确认列表长度。", site);
  }
}
function __listSet(a, i, v, site) { __listCheckIndex(a, i, site); a[Number(i)] = v; return undefined; }
function __listRemoveAt(a, i, site) { __listCheckIndex(a, i, site); return a.splice(Number(i), 1)[0]; }
function __listContains(a, v) { for (const item of a) { if (__eq(item, v)) return true; } return false; }
function __listSort(a) {
  // 与解释器 sorted(recv) 一致：Int/Float 按数值、String 按码点升序，稳定排序，返回新列表
  const out = a.slice();
  out.sort((x, y) => {
    if (typeof x === "string") return __strCmp(x, y);
    return x < y ? -1 : (x > y ? 1 : 0);
  });
  return out;
}
function __listSortBy(a, cmp, site) {
  // 与解释器 cmp_to_key(compare) 一致：只取比较结果的符号，稳定排序，返回新列表
  const out = a.slice();
  out.sort((x, y) => {
    const c = __call(cmp, site, [x, y]);
    return c < 0n ? -1 : (c > 0n ? 1 : 0);
  });
  return out;
}
function __recordUpdate(rec, updates) { return __record(rec.__t, Object.assign({}, rec.__f, updates)); }
function __field(rec, name, site) {
  if (rec && rec.__r === true && Object.prototype.hasOwnProperty.call(rec.__f, name)) {
    return rec.__f[name];
  }
  __fault("E0311", `这个值上没有字段「${name}」`, "检查记录类型里声明了哪些字段。", site);
}

// ---- 第三层：函数值、接口方法分派、集合与可恢复错误处理 ----

function __typeName(v) {
  if (typeof v === "bigint") return "Int";
  if (typeof v === "number") return "Float";
  if (typeof v === "string") return "String";
  if (typeof v === "boolean") return "Bool";
  if (Array.isArray(v)) return "List";
  if (v instanceof Map) return "HashMap";
  if (v instanceof Set) return "HashSet";
  if (v && v.__e === true) return v.__t;
  if (v && v.__r === true) return v.__t;
  return undefined;
}

function __dispatch(recv, name, site) {
  const t = __typeName(recv);
  const fn = __METHODS[t + "\u0000" + name];
  if (typeof fn !== "function") {
    __fault("E0311", `类型 ${t} 没有找到方法「${name}」的实现`,
      "确认该类型已经用 impl 实现了对应接口方法。", site);
  }
  return fn;
}

function __panic(message, site) { __abort(message, site); }
function __commandArgs() { return __isNode ? process.argv.slice(2) : []; }
function __timeNow() { return BigInt(Math.floor(Date.now() / 1000)); }
function __timeNowMs() { return BigInt(Date.now()); }
function __fromCodePoint(code) {
  if (code < 0n || code > 0x10FFFFn) return __enum("Option", "None", []);
  const n = Number(code);
  if (n >= 0xD800 && n <= 0xDFFF) return __enum("Option", "None", []);
  return __enum("Option", "Some", [String.fromCodePoint(n)]);
}

// ---- 正则公共子集：与 src/ya/regex_compat.py 的 translate_for_python 逐条镜像 ----
const __REGEX_INVALID = "正则表达式无效：写法有误，请检查括号、方括号与转义是否配对";
function __yaRegexGroupNameOk(name) {
  return /^[\p{L}_][\p{L}\p{N}_]*$/u.test(name);
}
function __yaRegexPrepare(pattern) {
  // 返回 { ok: true, p: 翻译后的模式, f: 标志 } 或 { ok: false, msg: 中文错误 }。
  // 公共子集与解释器一致：支持 (?i)(?m)(?s) 前置标志、命名分组/命名反向引用双向翻译、
  // 两侧都拒绝后行断言、原子/注释/条件分组、占有量词、\p{} / \N{} / \A / \Z。
  let out = "";
  let flags = "u";
  let i = 0;
  const n = pattern.length;
  let inClass = false;
  let seenContent = false;
  const fail = (msg) => ({ ok: false, msg: msg || __REGEX_INVALID });
  while (i < n) {
    const c = pattern[i];
    if (c === "\\") {
      if (i + 1 >= n) return fail();
      const nxt = pattern[i + 1];
      if ((nxt === "p" || nxt === "P") && pattern[i + 2] === "{") return fail("不支持的正则写法：\\p{...} / \\P{...}（Unicode 属性），请改用字符范围");
      if (nxt === "N" && pattern[i + 2] === "{") return fail("不支持的正则写法：\\N{...}，请改用字面字符或 \\uXXXX");
      if (nxt === "A" || nxt === "Z") return fail("不支持的正则写法：\\A / \\Z 锚点，请改用 ^ 和 $");
      out += pattern.slice(i, i + 2);
      i += 2;
      seenContent = true;
      continue;
    }
    if (inClass) {
      if (c === "]") inClass = false;
      out += c;
      i += 1;
      continue;
    }
    if (c === "[") {
      inClass = true;
      out += c;
      i += 1;
      if (i < n && pattern[i] === "^") { out += "^"; i += 1; }
      if (i < n && pattern[i] === "]") { out += "]"; i += 1; }
      seenContent = true;
      continue;
    }
    if (c === "(") {
      if (i + 1 < n && pattern[i + 1] === "?") {
        if (i + 2 >= n) return fail();
        const k = pattern[i + 2];
        if (k === ":" || k === "=" || k === "!") {
          out += pattern.slice(i, i + 3);
          i += 3;
          seenContent = true;
          continue;
        }
        if (k === "<") {
          if (pattern[i + 3] === "=" || pattern[i + 3] === "!") return fail("暂不支持后行断言 (?<=...) / (?<!...)");
          const end = pattern.indexOf(">", i + 3);
          if (end === -1) return fail();
          const name = pattern.slice(i + 3, end);
          if (!__yaRegexGroupNameOk(name)) return fail();
          out += "(?<" + name + ">";
          i = end + 1;
          seenContent = true;
          continue;
        }
        if (k === "P") {
          if (pattern[i + 3] === "<") {
            const end = pattern.indexOf(">", i + 4);
            if (end === -1) return fail();
            const name = pattern.slice(i + 4, end);
            if (!__yaRegexGroupNameOk(name)) return fail();
            out += "(?<" + name + ">";
            i = end + 1;
            seenContent = true;
            continue;
          }
          if (pattern[i + 3] === "=") {
            const end = pattern.indexOf(")", i + 4);
            if (end === -1) return fail();
            const name = pattern.slice(i + 4, end);
            if (!__yaRegexGroupNameOk(name)) return fail();
            out += "\\k<" + name + ">";
            i = end + 1;
            seenContent = true;
            continue;
          }
          return fail();
        }
        if (k === ">") return fail("不支持的正则写法：原子分组 (?>...)");
        if (k === "#") return fail("不支持的正则写法：注释分组 (?#...)");
        if (k === "(") return fail("不支持的正则写法：条件分组 (?(...)...)");
        if (/[A-Za-z]/.test(k)) {
          let j = i + 2;
          let fl = "";
          while (j < n && /[A-Za-z]/.test(pattern[j])) { fl += pattern[j]; j += 1; }
          for (const ch of fl) {
            if (ch !== "i" && ch !== "m" && ch !== "s") {
              return fail("不支持的标志「" + ch + "」：只支持 i、m、s（忽略大小写、多行、点号匹配换行）");
            }
          }
          if (seenContent) return fail("不支持内联标志分组：请把 (?i) 等标志写在整条正则的最前面");
          if (pattern[j] === ":") return fail("不支持内联标志分组 (?i:...)：请把 (?i) 写在整条正则的最前面");
          if (pattern[j] === ")") {
            for (const ch of fl) if (!flags.includes(ch)) flags += ch;
            i = j + 1;
            seenContent = true;
            continue;
          }
          return fail();
        }
        return fail();
      }
      out += c;
      i += 1;
      seenContent = true;
      continue;
    }
    if (c === "*" || c === "+" || c === "?") {
      if (pattern[i + 1] === "+") return fail("不支持占有量词（如 a++、a?+、a{2,}+）：请改用普通量词");
      out += c;
      i += 1;
      seenContent = true;
      continue;
    }
    if (c === "}") {
      if (pattern[i + 1] === "+") return fail("不支持占有量词（如 a++、a?+、a{2,}+）：请改用普通量词");
      out += c;
      i += 1;
      seenContent = true;
      continue;
    }
    out += c;
    i += 1;
    seenContent = true;
  }
  if (inClass) return fail();
  return { ok: true, p: out, f: flags };
}
function __regexMatches(pattern, text) {
  const prep = __yaRegexPrepare(pattern);
  if (!prep.ok) return __err(prep.msg);
  try { return __ok(new RegExp(prep.p, prep.f).test(text)); }
  catch (e) { return __err(__REGEX_INVALID); }
}
function __regexFindAll(pattern, text) {
  const prep = __yaRegexPrepare(pattern);
  if (!prep.ok) return __err(prep.msg);
  try {
    const re = new RegExp(prep.p, prep.f + "g");
    const out = [];
    for (const m of text.matchAll(re)) out.push(m[0]);
    return __ok(out);
  } catch (e) { return __err(__REGEX_INVALID); }
}
function __regexReplace(pattern, text, replacement) {
  const prep = __yaRegexPrepare(pattern);
  if (!prep.ok) return __err(prep.msg);
  try {
    const re = new RegExp(prep.p, prep.f + "g");
    return __ok(text.replace(re, () => replacement));
  } catch (e) { return __err(__REGEX_INVALID); }
}
function __regexSplit(pattern, text) {
  const prep = __yaRegexPrepare(pattern);
  if (!prep.ok) return __err(prep.msg);
  try {
    if (prep.p === "") return __ok([""].concat(Array.from(text), [""]));
    return __ok(text.split(new RegExp(prep.p, prep.f)));
  } catch (e) { return __err(__REGEX_INVALID); }
}

function __strTryToInt(s) {
  const text = s.trim();
  const m = /^([+-]?)([0-9]+)$/.exec(text);
  if (!m) return __enum("Option", "None", []);
  let value = BigInt(m[2]);
  if (m[1] === "-") value = -value;
  if (value < __INT_MIN || value > __INT_MAX) return __enum("Option", "None", []);
  return __enum("Option", "Some", [value]);
}
function __strTryToFloat(s) {
  const text = s.trim();
  if (!/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(text)) {
    return __enum("Option", "None", []);
  }
  return __enum("Option", "Some", [Number(text)]);
}
function __strTryAt(s, i) {
  const cs = __strChars(s);
  if (i < 0n || i >= BigInt(cs.length)) return __enum("Option", "None", []);
  return __enum("Option", "Some", [cs[Number(i)]]);
}
function __listTryGet(a, i) {
  if (i < 0n || i >= BigInt(a.length)) return __enum("Option", "None", []);
  return __enum("Option", "Some", [a[Number(i)]]);
}

function __mapLen(m) { return BigInt(m.size); }
function __mapIsEmpty(m) { return m.size === 0; }
function __mapGet(m, k) {
  return m.has(k) ? __enum("Option", "Some", [m.get(k)]) : __enum("Option", "None", []);
}
function __mapContainsKey(m, k) { return m.has(k); }
function __mapInsert(m, k, v) {
  if (m.has(k)) {
    const old = m.get(k);
    m.set(k, v);
    return __enum("Option", "Some", [old]);
  }
  m.set(k, v);
  return __enum("Option", "None", []);
}
function __mapRemove(m, k) {
  if (!m.has(k)) return __enum("Option", "None", []);
  const old = m.get(k);
  m.delete(k);
  return __enum("Option", "Some", [old]);
}
function __mapKeys(m) { return Array.from(m.keys()); }
function __mapValues(m) { return Array.from(m.values()); }
function __mapClear(m) { m.clear(); return undefined; }

function __setLen(s) { return BigInt(s.size); }
function __setIsEmpty(s) { return s.size === 0; }
function __setContains(s, v) { return s.has(v); }
function __setInsert(s, v) {
  if (s.has(v)) return false;
  s.add(v);
  return true;
}
function __setRemove(s, v) {
  if (s.has(v)) { s.delete(v); return true; }
  return false;
}
function __setClear(s) { s.clear(); return undefined; }

function __optIsSome(v) { return v.__v === "Some"; }
function __optIsNone(v) { return v.__v === "None"; }
function __optOkOr(v, thunk) {
  return v.__v === "Some" ? __ok(v.__f[0]) : __err(thunk());
}
function __resIsOk(v) { return v.__v === "Ok"; }
function __resIsErr(v) { return v.__v === "Err"; }
function __resOkOpt(v) {
  return v.__v === "Ok" ? __enum("Option", "Some", [v.__f[0]]) : __enum("Option", "None", []);
}
function __resErrOpt(v) {
  return v.__v === "Err" ? __enum("Option", "Some", [v.__f[0]]) : __enum("Option", "None", []);
}
function __resMapErr(v, fn, site) {
  if (v.__v === "Ok") return v;
  return __err(__call(fn, site, [v.__f[0]]));
}
'''


def _collect_modules(entry: Module) -> list[Module]:
    order: list[Module] = []
    seen: set[int] = set()

    def visit(m: Module) -> None:
        if id(m) in seen:
            return
        seen.add(id(m))
        for imp in m.imports.values():
            visit(imp)
        order.append(m)

    visit(entry)
    return order


def _js_str(text: str) -> str:
    """把文本编码为安全的 JavaScript 字符串字面量（避免提前闭合 HTML 的 script）。"""
    return json.dumps(text, ensure_ascii=False).replace("</", "<\\/")


def _validate_entry(entry: Module) -> None:
    main_sym = entry.functions.get("main")
    if main_sym is None:
        raise CompileError([Diagnostic(
            "E0401", "程序里找不到入口函数 main",
            Span(1, 1, 1),
            "在文件里写一个 fn main() { ... }，程序会从这里开始运行。",
        )])
    if len(main_sym.decl.params) != 0:
        raise CompileError([Diagnostic(
            "E0302", f"入口函数 main 不能有参数，这里却写了 {len(main_sym.decl.params)} 个",
            main_sym.span,
            "把 main 写成 fn main() { ... } 的形式；需要读输入可以用 input()。",
        )])


class _JsEmitter:
    def __init__(self, entry: Module) -> None:
        self.entry = entry
        self.modules = _collect_modules(entry)
        self.sym_names: dict[int, str] = {}
        self.fn_names: dict[int, str] = {}
        self.next_var = 0
        self.next_fn = 0
        self.next_tmp = 0
        self._fn_counter = 0
        self.global_fn_ids: set[int] = set()
        for m in self.modules:
            for item in m.program.items:
                if isinstance(item, N.FnDecl):
                    self.fn_name(item.sym)
                    self.global_fn_ids.add(id(item.sym))
            for im in getattr(m, "impls", []) or []:
                for fn in im.methods:
                    if getattr(fn, "sym", None) is not None:
                        self.fn_name(fn.sym)
                        self.global_fn_ids.add(id(fn.sym))

    # ---- 名字与位置 ----

    def fn_name(self, sym: Any) -> str:
        key = id(sym)
        if key not in self.fn_names:
            self.next_fn += 1
            self.fn_names[key] = f"$f{self.next_fn}"
        return self.fn_names[key]

    def var_name(self, sym: Any) -> str:
        key = id(sym)
        if key not in self.sym_names:
            self.next_var += 1
            self.sym_names[key] = f"$v{self.next_var}"
        return self.sym_names[key]

    def tmp(self, label: str = "t") -> str:
        self.next_tmp += 1
        return f"$_{label}{self.next_tmp}"

    @staticmethod
    def _site(node: Any, span: Span | None = None) -> str:
        span = span or node.span
        mod = getattr(node, "module", None)
        path = getattr(mod, "display", "")
        return "[" + ",".join([
            _js_str(path), str(span.line), str(span.column), str(max(1, span.length)),
        ]) + "]"

    # ---- 顶层 ----

    def emit(self) -> str:
        sources: dict[str, str] = {}
        for m in self.modules:
            sources[m.display] = m.source
        chunk: list[str] = []
        method_table: dict[str, str] = {}
        for m in self.modules:
            for item in m.program.items:
                if isinstance(item, N.FnDecl):
                    chunk.extend(self.fn(item))
            for im in getattr(m, "impls", []) or []:
                owner = getattr(getattr(im, "sym", None), "owner", None)
                tname = owner.name if owner is not None else str(im.type_name).split("<")[0].strip()
                for fn in im.methods:
                    sym = getattr(fn, "sym", None)
                    if sym is not None:
                        method_table[tname + "\u0000" + fn.name] = self.fn_name(sym)
                        chunk.extend(self.fn(fn))
        table_entries = ", ".join(
            f"{_js_str(k)}: {v}" for k, v in sorted(method_table.items()))
        chunk.insert(0, f"const __METHODS = {{{table_entries}}};")
        main_sym = self.entry.functions["main"]
        main_name = self.fn_name(main_sym)
        entry_site = "[" + ",".join([_js_str(self.entry.display), "1", "1", "1"]) + "]"
        chunk.extend([
            "",
            "try {",
            f"  __call({main_name}, {entry_site}, []);",
            "} catch (e) {",
            "  if (e instanceof __YaFault) {",
            "    __emit(__renderFault(e.diag), true);",
            "    if (__isNode) process.exitCode = 1;",
            "  } else if (e && e.__yaExit === true) {",
            "    if (__isNode) process.exitCode = Number(BigInt.asUintN(8, e.code));",
            "  } else {",
            "    throw e;",
            "  }",
            "}",
        ])
        sources_js = json.dumps(sources, ensure_ascii=False).replace("</", "<\\/")
        runtime = _RUNTIME.replace("/*__SOURCES__*/{}", sources_js)
        return runtime + "\n" + "\n".join(chunk) + "\n"

    # ---- 声明 ----

    def fn(self, fn: N.FnDecl) -> list[str]:
        name = self.fn_name(fn.sym)
        params = ", ".join(self.var_name(p.sym) for p in fn.params)
        lines = [
            "",
            f"function {name}({params}) {{",
            "  try {",
        ]
        lines.extend(self.block_value(fn.body, 4))
        lines.extend([
            "  } catch (e) {",
            "    if (e && e.__yaReturn === true) return e.value;",
            "    throw e;",
            "  }",
            "}",
            f"{name}.__yaName = {_js_str(fn.name)};",
        ])
        return lines

    def fn_value(self, params: list[N.Param], body: N.Block,
                 name: str | None = None) -> str:
        """把 lambda / 局部函数编译为箭头函数（闭包依赖 JS 词法作用域）。"""
        rendered = ", ".join(self.var_name(p.sym) for p in params)
        arrow: list[str] = [f"(({rendered}) => {{", "  try {"]
        arrow.extend(self.block_value(body, 4))
        arrow.extend([
            "  } catch (e) {",
            "    if (e && e.__yaReturn === true) return e.value;",
            "    throw e;",
            "  }",
            "})",
        ])
        if name is None:
            return "\n".join(arrow)
        t = self.tmp("fn")
        lines = ["(() => {", f"  const {t} = " + "\n".join(arrow).lstrip() + ";"]
        lines.append(f"  {t}.__yaName = {_js_str(name)};")
        lines.append(f"  return {t};")
        lines.append("})()")
        return "\n".join(lines)

    def builtin_value(self, name: str, node: Any) -> str:
        """把内建函数当作一等值使用时，包装成可直接调用的 JS 函数。"""
        site = self._site(node)
        if name == "print":
            return "((...a) => __print(a))"
        if name == "print_err":
            return "((...a) => __printErr(a))"
        if name == "input":
            return f"(() => __input({site}))"
        if name in ("abort", "panic"):
            return f"((m) => __abort(m, {site}))"
        simple = {
            "read_file": "__readFile",
            "write_file": "__writeFile",
            "append_file": "__appendFile",
            "env_get": "__envGet",
            "join_text": "__joinText",
            "exit": "__exit",
            "random": "__random",
            "command_args": "__commandArgs",
            "time_now": "__timeNow",
            "time_now_ms": "__timeNowMs",
            "from_code_point": "__fromCodePoint",
            "regex_matches": "__regexMatches",
            "regex_find_all": "__regexFindAll",
            "regex_replace": "__regexReplace",
            "regex_split": "__regexSplit",
        }
        if name in simple:
            return simple[name]
        raise AssertionError(f"内建函数 {name} 不能当作值使用")

    # ---- 语句与块 ----

    def block_value(self, block: N.Block, indent: int) -> list[str]:
        """把块编译为带返回值的函数体：最后一个表达式用 return 交出值。"""
        pad = " " * indent
        items = block.items
        out: list[str] = []
        if not items:
            return [pad + "return undefined;"]
        for item in items[:-1]:
            out.extend(self.stmt(item, indent))
        last = items[-1]
        if isinstance(last, N.ExprStmt):
            out.append(pad + f"return {self.expr(last.expr)};")
        elif isinstance(last, N.Block):
            out.append(pad + f"return {self.block_expr(last)};")
        elif isinstance(last, N.ReturnStmt):
            out.extend(self.stmt(last, indent))
            out.append(pad + "return undefined;")
        else:
            out.extend(self.stmt(last, indent))
            out.append(pad + "return undefined;")
        return out

    def block_stmt(self, block: N.Block, indent: int) -> list[str]:
        out: list[str] = []
        for item in block.items:
            out.extend(self.stmt(item, indent))
        return out

    def block_expr(self, block: N.Block) -> str:
        lines = ["(() => {"]
        lines.extend(self.block_value(block, 4))
        lines.append("})()")
        return "\n".join(lines)

    def stmt(self, node: Any, indent: int) -> list[str]:
        pad = " " * indent
        if isinstance(node, N.FnDecl):
            value = self.fn_value(node.params, node.body, node.name)
            return [pad + f"let {self.var_name(node.sym)} = {value};"]
        if isinstance(node, N.VarDecl):
            value = self.expr(node.value) if node.value is not None else "undefined"
            return [pad + f"let {self.var_name(node.sym)} = {value};"]
        if isinstance(node, N.Assign):
            return self.assign_stmt(node, pad)
        if isinstance(node, N.LetDestructure):
            t = self.tmp("rec")
            out = [pad + f"const {t} = {self.expr(node.value)};"]
            self._emit_destructure(node.pattern, t, out, pad)
            return out
        if isinstance(node, N.ReturnStmt):
            value = self.expr(node.value) if node.value is not None else "undefined"
            return [pad + f"throw new __Return({value});"]
        if isinstance(node, (N.BreakStmt, N.ContinueStmt)):
            cls = "__Break" if isinstance(node, N.BreakStmt) else "__Continue"
            return [pad + f"throw new {cls}();"]
        if isinstance(node, N.WhileStmt):
            out = [pad + f"while ({self.expr(node.cond)}) {{", pad + "  try {"]
            out.extend(self.block_stmt(node.body, indent + 4))
            out.extend([
                pad + "  } catch (e) {",
                pad + "    if (e instanceof __Break) break;",
                pad + "    if (e instanceof __Continue) continue;",
                pad + "    throw e;",
                pad + "  }",
                pad + "}",
            ])
            return out
        if isinstance(node, N.ForRangeStmt):
            return self.for_loop(node, indent)
        if isinstance(node, N.Block):
            out = [pad + "{"]
            out.extend(self.block_stmt(node, indent + 4))
            out.append(pad + "}")
            return out
        if isinstance(node, N.ExprStmt):
            return [pad + f"{self.expr(node.expr)};"]
        raise AssertionError(f"未处理的语句节点：{type(node).__name__}")

    def assign_stmt(self, node: N.Assign, pad: str) -> list[str]:
        target = node.target
        site = self._site(node)
        op = node.op
        if isinstance(target, N.IndexExpr):
            # 列表元素赋值：接收者与下标各求值一次；复合赋值复用二元运算的溢出/除零检查
            r = self.tmp("recv")
            i = self.tmp("idx")
            recv = self.expr(target.receiver)
            idx = self.expr(target.index)
            elem_ty = target.ty or "Int"
            val = self.expr(node.value)
            if op == "=":
                setter = f"__listSet({r}, {i}, {val}, {site});"
            else:
                current = f"__listGet({r}, {i}, {site})"
                combined = self.binary_js(op[:-1], current, val, elem_ty, site)
                setter = f"__listSet({r}, {i}, {combined}, {site});"
            return [
                pad + "{",
                pad + f"  const {r} = {recv};",
                pad + f"  const {i} = {idx};",
                pad + "  " + setter,
                pad + "}",
            ]
        var = self.var_name(target.sym)
        if op == "=":
            return [pad + f"{var} = {self.expr(node.value)};"]
        combined = self.binary_js(op[:-1], var, self.expr(node.value),
                                  (target.ty or "Int"), site)
        return [pad + f"{var} = {combined};"]

    def for_loop(self, node: N.ForRangeStmt, indent: int) -> list[str]:
        pad = " " * indent
        v = self.var_name(node.var.sym)
        iterable = node.iterable
        if isinstance(iterable, N.RangeExpr):
            start_t = self.tmp("start")
            end_t = self.tmp("end")
            out = [
                pad + "{",
                pad + f"  const {start_t} = {self.expr(iterable.start)};",
                pad + f"  const {end_t} = {self.expr(iterable.end)};",
            ]
            if iterable.inclusive:
                out.extend([
                    pad + f"  if ({end_t} === __INT_MAX && {start_t} <= {end_t}) {{",
                    pad + f"    __fault(\"E0702\", \"for 的区间终点是 Int 的最大值，无法再多算一次\", "
                             f"\"把终点改小一点；要数到最大值可以先数到 最大值 - 1 再单独处理最后一步。\", "
                             f"{self._site(iterable)});",
                    pad + "  }",
                ])
                out.append(pad + f"  for (let {v} = {start_t}; {v} <= {end_t}; {v} += 1n) {{")
            else:
                out.append(pad + f"  for (let {v} = {start_t}; {v} < {end_t}; {v} += 1n) {{")
            out.append(pad + "    try {")
            out.extend(self.block_stmt(node.body, indent + 8))
            out.extend(self._loop_catch_lines(pad + "    "))
            out.append(pad + "  }")
            out.append(pad + "}")
            return out
        it_base = (iterable.ty or "").split("<", 1)[0].strip()
        iter_expr = self.expr(iterable)
        if it_base == "HashMap":
            iter_expr = f"__mapKeys({iter_expr})"
        out = [pad + f"for (const {v} of {iter_expr}) {{"]
        out.append(pad + "  try {")
        out.extend(self.block_stmt(node.body, indent + 4))
        out.extend(self._loop_catch_lines(pad + "  "))
        out.append(pad + "}")
        return out

    @staticmethod
    def _loop_catch_lines(pad: str) -> list[str]:
        return [
            pad + "} catch (e) {",
            pad + "  if (e instanceof __Break) break;",
            pad + "  if (e instanceof __Continue) continue;",
            pad + "  throw e;",
            pad + "}",
        ]

    # ---- 表达式 ----

    def expr(self, node: Any) -> str:
        if isinstance(node, N.IntLit):
            return f"({node.value}n)"
        if isinstance(node, N.FloatLit):
            return f"({repr(node.value)})"
        if isinstance(node, N.BoolLit):
            return "true" if node.value else "false"
        if isinstance(node, N.StringLit):
            return self.string(node)
        if isinstance(node, N.VarRef):
            return self.var_ref(node)
        if isinstance(node, N.Unary):
            return self.unary(node)
        if isinstance(node, N.TryExpr):
            tmp = self.tmp("try")
            return "\n".join([
                "(() => {",
                f"  const {tmp} = {self.expr(node.operand)};",
                f"  if ({tmp} && ({tmp}.__v === \"Err\" || {tmp}.__v === \"None\")) throw new __Return({tmp});",
                f"  return {tmp}.__f[0];",
                "})()",
            ])
        if isinstance(node, N.Binary):
            return self.binary(node)
        if isinstance(node, N.Call):
            return self.call(node)
        if isinstance(node, N.CallExpr):
            callee = self.expr(node.callee)
            rendered = ", ".join(self.expr(a) for a in node.args)
            return f"__call({callee}, {self._site(node)}, [{rendered}])"
        if isinstance(node, N.LambdaExpr):
            return self.fn_value(node.params, node.body)
        if isinstance(node, N.MethodCall):
            return self.method(node)
        if isinstance(node, N.Block):
            return self.block_expr(node)
        if isinstance(node, N.IfExpr):
            return self.if_expr(node)
        if isinstance(node, N.ListLit):
            return "[" + ", ".join(self.expr(x) for x in node.items) + "]"
        if isinstance(node, N.ConstructExpr):
            owner = "Option" if node.ctor in ("Some", "None") else "Result"
            args = ", ".join(self.expr(a) for a in node.args)
            return f"__enum({_js_str(owner)}, {_js_str(node.ctor)}, [{args}])"
        if isinstance(node, N.RecordUpdate):
            base = self.expr(node.base)
            updates = ", ".join(f"{_js_str(fname)}: {self.expr(value)}"
                                for fname, _, value in node.fields)
            return f"__recordUpdate({base}, {{{updates}}})"
        if isinstance(node, N.RecordLit):
            tname = node.type_info.name if node.type_info is not None else node.type_name
            fields = ", ".join(f"{_js_str(fname)}: {self.expr(value)}"
                               for fname, _, value in node.fields)
            return f"__record({_js_str(tname)}, {{{fields}}})"
        if isinstance(node, N.FieldAccess):
            return (f"__field({self.expr(node.receiver)}, {_js_str(node.name)}, "
                    f"{self._site(node, node.name_span)})")
        if isinstance(node, N.IndexExpr):
            recv_ty = node.receiver.ty or ""
            if recv_ty == "String":
                return (f"__strAt({self.expr(node.receiver)}, {self.expr(node.index)}, "
                        f"{self._site(node.index)})")
            return (f"__listGet({self.expr(node.receiver)}, {self.expr(node.index)}, "
                    f"{self._site(node.index)})")
        if isinstance(node, N.MatchExpr):
            return self.match(node)
        raise AssertionError(f"未处理的表达式节点：{type(node).__name__}")

    def string(self, node: N.StringLit) -> str:
        if not node.parts:
            return '""'
        chunks: list[str] = []
        for part in node.parts:
            if part[0] == "text":
                if part[1]:
                    chunks.append(_js_str(part[1]))
            else:
                chunks.append(f"__toText({self.expr(part[1])}, false)")
        if len(chunks) == 1:
            return chunks[0]
        return "(" + " + ".join(chunks) + ")"

    def var_ref(self, node: N.VarRef) -> str:
        sym = node.sym
        if sym.kind == "ctor":
            tname = sym.owner.name if sym.owner is not None else sym.ty
            variant = sym.variant or sym.name
            if sym.arity and sym.arity > 0:
                return (f"((...a) => __enum({_js_str(tname)}, {_js_str(variant)}, a))")
            return f"__enum({_js_str(tname)}, {_js_str(variant)}, [])"
        if sym.kind == "builtin":
            return self.builtin_value(sym.name, node)
        if sym.kind == "fn":
            if id(sym) in self.global_fn_ids:
                return self.fn_name(sym)
            return self.var_name(sym)
        if sym.kind == "method":
            return self.fn_name(sym)
        return self.var_name(sym)

    def unary(self, node: N.Unary) -> str:
        operand = self.expr(node.operand)
        if node.op == "-":
            if node.ty == "Int":
                return f"__ineg({operand}, {self._site(node)})"
            return f"(-{operand})"
        if node.op == "not":
            return f"(!{operand})"
        raise AssertionError(node.op)

    def binary(self, node: N.Binary) -> str:
        return self.binary_js(node.op, self.expr(node.left), self.expr(node.right),
                              node.left.ty or "Int", self._site(node))

    def binary_js(self, op: str, left: str, right: str, lty: str, site: str) -> str:
        if op == "and":
            return f"({left} && {right})"
        if op == "or":
            return f"({left} || {right})"
        if op == "+":
            if lty == "String":
                return f"({left} + {right})"
            if lty == "Float":
                return f"({left} + {right})"
            return f"__iadd({left}, {right}, {site})"
        if op == "-":
            if lty == "Float":
                return f"({left} - {right})"
            return f"__isub({left}, {right}, {site})"
        if op == "*":
            if lty == "Float":
                return f"({left} * {right})"
            return f"__imul({left}, {right}, {site})"
        if op == "/":
            if lty == "Float":
                return f"__fdiv({left}, {right}, {site})"
            return f"__idiv({left}, {right}, {site})"
        if op == "%":
            return f"__imod({left}, {right}, {site})"
        if op == "**":
            if lty == "Float":
                return f"__fpow({left}, {right}, {site})"
            return f"__ipow({left}, {right}, {site})"
        if op == "&":
            return f"__band({left}, {right}, {site})"
        if op == "|":
            return f"__bor({left}, {right}, {site})"
        if op == "^":
            return f"__bxor({left}, {right}, {site})"
        if op == "<<":
            return f"__ishl({left}, {right}, {site})"
        if op == ">>":
            return f"__ishr({left}, {right}, {site})"
        if op == "==":
            return f"__eq({left}, {right})"
        if op == "!=":
            return f"(!__eq({left}, {right}))"
        if op in ("<", "<=", ">", ">="):
            if lty == "String":
                return f"(__strCmp({left}, {right}) {op} 0)"
            return f"({left} {op} {right})"
        raise AssertionError(op)

    def call(self, node: N.Call) -> str:
        return self.invocation(node.sym, node.name, node.args, node)

    def invocation(self, sym: Any, name: str, args: list[N.Node], node: Any) -> str:
        if sym.kind == "builtin":
            rendered = ", ".join(self.expr(a) for a in args)
            site = self._site(node)
            if name == "print":
                return f"__print([{rendered}])"
            if name == "print_err":
                return f"__printErr([{rendered}])"
            if name == "input":
                return f"__input({site})"
            if name == "read_file":
                return f"__readFile({rendered})"
            if name == "write_file":
                return f"__writeFile({rendered})"
            if name == "append_file":
                return f"__appendFile({rendered})"
            if name == "env_get":
                return f"__envGet({rendered})"
            if name == "join_text":
                return f"__joinText({rendered})"
            if name == "exit":
                return f"__exit({rendered})"
            if name == "random":
                return "__random()"
            if name == "abort":
                return f"__abort({rendered}, {site})"
            if name == "panic":
                return f"__abort({rendered}, {site})"
            if name == "command_args":
                return "__commandArgs()"
            if name == "time_now":
                return "__timeNow()"
            if name == "time_now_ms":
                return "__timeNowMs()"
            if name == "from_code_point":
                return f"__fromCodePoint({rendered})"
            if name in ("HashMap", "Map"):
                return "new Map()"
            if name in ("HashSet", "Set"):
                return "new Set()"
            if name == "regex_matches":
                return f"__regexMatches({rendered})"
            if name == "regex_find_all":
                return f"__regexFindAll({rendered})"
            if name == "regex_replace":
                return f"__regexReplace({rendered})"
            if name == "regex_split":
                return f"__regexSplit({rendered})"
            raise AssertionError(name)
        if sym.kind == "ctor":
            tname = sym.owner.name if sym.owner is not None else (sym.ty or name)
            variant = sym.variant or name
            rendered = ", ".join(self.expr(a) for a in args)
            return f"__enum({_js_str(tname)}, {_js_str(variant)}, [{rendered}])"
        if sym.kind in ("let", "var", "param") or (
                sym.kind == "fn" and id(sym) not in self.global_fn_ids):
            # 变量里保存的函数值 / 局部函数：调用时读取对应变量，而不是按函数声明命名。
            fn_name = self.var_name(sym)
        else:
            fn_name = self.fn_name(sym)
        rendered = ", ".join(self.expr(a) for a in args)
        return f"__call({fn_name}, {self._site(node)}, [{rendered}])"

    def method(self, node: N.MethodCall) -> str:
        if getattr(node, "sym", None) is not None:
            return self.invocation(node.sym, node.name, node.args, node)
        recv = self.expr(node.receiver)
        args = [self.expr(a) for a in node.args]
        name = node.name
        rty = node.receiver.ty or ""
        site = self._site(node, node.name_span)
        user = getattr(node, "user_method", None)
        if user is not None:
            if isinstance(getattr(user, "decl", None), N.TraitMethod):
                # 接口约束（类型变量）调用：按运行时类型动态分派，接收者只求值一次。
                r = self.tmp("recv")
                rest = "".join(", " + a for a in args)
                return (f"(({r}) => __call(__dispatch({r}, {_js_str(name)}, {site}), "
                        f"{site}, [{r}{rest}]))({recv})")
            values = ", ".join([recv] + args)
            return f"__call({self.fn_name(user)}, {site}, [{values}])"
        base = rty.split("<", 1)[0].strip()
        if base == "List":
            if name == "len":
                return f"__listLen({recv})"
            if name == "get":
                return f"__listGet({recv}, {args[0]}, {site})"
            if name == "try_get":
                return f"__listTryGet({recv}, {args[0]})"
            if name == "push":
                return f"__listPush({recv}, {args[0]})"
            if name == "set":
                return f"__listSet({recv}, {args[0]}, {args[1]}, {site})"
            if name == "remove_at":
                return f"__listRemoveAt({recv}, {args[0]}, {site})"
            if name == "contains":
                return f"__listContains({recv}, {args[0]})"
            if name == "sort":
                return f"__listSort({recv})"
            if name == "sort_by":
                return f"__listSortBy({recv}, {args[0]}, {site})"
            raise AssertionError(name)
        if base in ("HashMap", "Map"):
            if name == "len":
                return f"__mapLen({recv})"
            if name == "is_empty":
                return f"__mapIsEmpty({recv})"
            if name == "get":
                return f"__mapGet({recv}, {args[0]})"
            if name == "contains_key":
                return f"__mapContainsKey({recv}, {args[0]})"
            if name == "insert":
                return f"__mapInsert({recv}, {args[0]}, {args[1]})"
            if name == "remove":
                return f"__mapRemove({recv}, {args[0]})"
            if name == "keys":
                return f"__mapKeys({recv})"
            if name == "values":
                return f"__mapValues({recv})"
            if name == "clear":
                return f"__mapClear({recv})"
            raise AssertionError(name)
        if base in ("HashSet", "Set"):
            if name == "len":
                return f"__setLen({recv})"
            if name == "is_empty":
                return f"__setIsEmpty({recv})"
            if name == "contains":
                return f"__setContains({recv}, {args[0]})"
            if name == "insert":
                return f"__setInsert({recv}, {args[0]})"
            if name == "remove":
                return f"__setRemove({recv}, {args[0]})"
            if name == "clear":
                return f"__setClear({recv})"
            raise AssertionError(name)
        if base == "Option":
            if name == "is_some":
                return f"__optIsSome({recv})"
            if name == "is_none":
                return f"__optIsNone({recv})"
            if name == "unwrap_or":
                r = self.tmp("recv")
                return (f"(({r}) => {r}.__v === \"Some\" ? {r}.__f[0] : "
                        f"({args[0]}))({recv})")
            if name == "ok_or":
                r = self.tmp("recv")
                return (f"(({r}) => {r}.__v === \"Some\" ? __ok({r}.__f[0]) : "
                        f"__err(({args[0]})))({recv})")
            raise AssertionError(name)
        if base == "Result":
            if name == "is_ok":
                return f"__resIsOk({recv})"
            if name == "is_err":
                return f"__resIsErr({recv})"
            if name == "unwrap_or":
                r = self.tmp("recv")
                return (f"(({r}) => {r}.__v === \"Ok\" ? {r}.__f[0] : "
                        f"({args[0]}))({recv})")
            if name == "ok":
                return f"__resOkOpt({recv})"
            if name == "err":
                return f"__resErrOpt({recv})"
            if name == "map_err":
                return f"__resMapErr({recv}, {args[0]}, {site})"
            raise AssertionError(name)
        if rty == "String":
            unary = {
                "len": f"__strLen({recv})",
                "to_string": f"__toText({recv}, false)",
                "trim": f"__strTrim({recv})",
            }
            if name in unary:
                return unary[name]
            if name == "to_int":
                return f"__strToInt({recv}, {site})"
            if name == "to_float":
                return f"__strToFloat({recv}, {site})"
            if name == "try_to_int":
                return f"__strTryToInt({recv})"
            if name == "try_to_float":
                return f"__strTryToFloat({recv})"
            if name == "try_at":
                return f"__strTryAt({recv}, {args[0]})"
            if name == "at":
                return f"__strAt({recv}, {args[0]}, {site})"
            if name == "slice":
                return f"__strSlice({recv}, {args[0]}, {args[1]}, {site})"
            if name == "find":
                return f"__strFind({recv}, {args[0]})"
            if name == "contains":
                return f"__strContains({recv}, {args[0]})"
            if name == "starts_with":
                return f"__strStartsWith({recv}, {args[0]})"
            if name == "ends_with":
                return f"__strEndsWith({recv}, {args[0]})"
            if name == "replace":
                return f"__strReplace({recv}, {args[0]}, {args[1]})"
            if name == "split":
                return f"__strSplit({recv}, {args[0]}, {site})"
            raise AssertionError(name)
        if rty == "Int":
            if name == "to_float":
                return f"__intToFloat({recv})"
            if name == "to_string":
                return f"__toText({recv}, false)"
            raise AssertionError(name)
        if rty == "Float":
            if name == "to_int":
                return f"__floatToInt({recv}, {site})"
            if name == "to_string":
                return f"__toText({recv}, false)"
            raise AssertionError(name)
        if rty == "Bool":
            if name == "to_string":
                return f"__toText({recv}, false)"
            raise AssertionError(name)
        if name == "to_string":
            return f"__toText({recv}, false)"
        raise AssertionError(f"未知接收者类型 {rty} 的方法 {name}")

    def if_expr(self, node: N.IfExpr) -> str:
        lines = ["(() => {", f"  if ({self.expr(node.cond)}) {{"]
        lines.extend(self.block_value(node.then_block, 4))
        branch = node.else_branch
        if branch is None:
            lines.append("  }")
            lines.append("  return undefined;")
        else:
            lines.append("  } else {")
            if isinstance(branch, N.Block):
                lines.extend(self.block_value(branch, 4))
            else:
                lines.append(f"    return {self.expr(branch)};")
            lines.append("  }")
        lines.append("})()")
        return "\n".join(lines)

    def _compile_pattern(self, pat: N.Pattern, val: str, checks: list[str],
                         pairs: list[tuple[str, str]], indent: int) -> None:
        """生成匹配 pat 的 JS 检查语句：不匹配就 return null，绑定值收集到 pairs。"""
        pad = " " * indent
        if isinstance(pat, N.WildcardPattern):
            return
        if isinstance(pat, N.BindPattern):
            pairs.append((self.var_name(pat.sym), val))
            return
        if isinstance(pat, N.LiteralPattern):
            lit = self._literal_js(pat.kind, pat.value)
            checks.append(f"{pad}if (!__eq({val}, {lit})) return null;")
            return
        if isinstance(pat, N.CtorPattern):
            checks.append(f"{pad}if (!({val} && {val}.__v === {_js_str(pat.name)})) return null;")
            for i, sub in enumerate(pat.args):
                t = self.tmp("p")
                checks.append(f"{pad}const {t} = {val}.__f[{i}];")
                self._compile_pattern(sub, t, checks, pairs, indent)
            return
        if isinstance(pat, N.RecordPattern):
            checks.append(f"{pad}if (!({val} && {val}.__r === true)) return null;")
            for fname, _, sub in pat.fields:
                t = self.tmp("p")
                checks.append(f"{pad}const {t} = {val}.__f[{_js_str(fname)}];")
                self._compile_pattern(sub, t, checks, pairs, indent)
            return
        if isinstance(pat, N.ListPattern):
            checks.append(
                f"{pad}if (!Array.isArray({val}) || {val}.length !== {len(pat.items)}) return null;")
            for i, sub in enumerate(pat.items):
                t = self.tmp("p")
                checks.append(f"{pad}const {t} = {val}[{i}];")
                self._compile_pattern(sub, t, checks, pairs, indent)
            return
        raise AssertionError(f"未处理的模式节点：{type(pat).__name__}")

    def _emit_destructure(self, pat: N.Pattern, val: str, lines: list[str], pad: str) -> None:
        """let 解构：把记录字段（可嵌套）绑定成 const 变量。"""
        if isinstance(pat, N.WildcardPattern):
            return
        if isinstance(pat, N.BindPattern):
            lines.append(f"{pad}const {self.var_name(pat.sym)} = {val};")
            return
        if isinstance(pat, N.RecordPattern):
            for fname, _, sub in pat.fields:
                if isinstance(sub, N.WildcardPattern):
                    continue
                t = self.tmp("f")
                lines.append(f"{pad}const {t} = {val}.__f[{_js_str(fname)}];")
                self._emit_destructure(sub, t, lines, pad)
            return
        raise AssertionError(f"let 解构不支持的模式：{type(pat).__name__}")

    def match(self, node: N.MatchExpr) -> str:
        s = self.tmp("scrut")
        lines = ["(() => {", f"  const {s} = {self.expr(node.scrutinee)};"]
        for arm in node.arms:
            m = self.tmp("m")
            p_var = self.tmp("p")
            checks: list[str] = []
            pairs: list[tuple[str, str]] = []
            self._compile_pattern(arm.pattern, p_var, checks, pairs, 4)
            lines.append(f"  const {m} = (({p_var}) => {{")
            lines.extend(checks)
            obj = ", ".join(f"{_js_str(slot)}: {expr}" for slot, expr in pairs)
            lines.append(f"    return {{{obj}}};")
            lines.append(f"  }})({s});")
            lines.append(f"  if ({m} !== null) {{")
            for slot, _ in pairs:
                lines.append(f"    const {slot} = {m}[{_js_str(slot)}];")
            if arm.guard is not None:
                lines.append(f"    if ({self.expr(arm.guard)}) {{")
                lines.extend(self.arm_body(arm, 6))
                lines.append("    }")
            else:
                lines.extend(self.arm_body(arm, 4))
            lines.append("  }")
        lines.append(
            f"  __fault(\"E0501\", `match 没有覆盖这个值的分支`, "
            f"\"补上对应分支，或在最后写一个 _ => ...。\", {self._site(node)});"
        )
        lines.append("})()")
        return "\n".join(lines)

    @staticmethod
    def _literal_js(ty: str, value: Any) -> str:
        if ty == "Int":
            return f"({value}n)"
        if ty == "Float":
            return repr(float(value))
        if ty == "Bool":
            return "true" if value else "false"
        return _js_str(value)

    def arm_body(self, arm: N.MatchArm, indent: int) -> list[str]:
        pad = " " * indent
        if isinstance(arm.body, N.Block):
            return self.block_value(arm.body, indent)
        return [pad + f"return {self.expr(arm.body)};"]


def emit_js(entry: Module) -> str:
    """把编译后的入口模块及其依赖生成一份独立的 ES Module 源码。"""
    _validate_entry(entry)
    return _JsEmitter(entry).emit()


def build_artifact(entry: Module, title: str | None = None) -> tuple[str, str]:
    """返回 (JavaScript 源码, 可直接在浏览器打开的 HTML 页面)。"""
    js = emit_js(entry)
    html = _html_page(title or entry.path.stem, js)
    return js, html


def _html_page(title: str, js: str) -> str:
    safe_title = (title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{safe_title} · 芽语言交互页</title>
  <style>
    :root {{ color-scheme: light; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
      background: #f3f8f4;
      color: #1d2b22;
      display: flex;
      justify-content: center;
      padding: 40px 16px;
    }}
    main {{
      width: min(760px, 100%);
      background: #ffffff;
      border: 1px solid #d7e6dc;
      border-radius: 14px;
      box-shadow: 0 12px 32px rgba(20, 87, 55, 0.08);
      padding: 28px 28px 24px;
    }}
    h1 {{ margin: 0 0 6px; font-size: 24px; color: #124a2f; }}
    .hint {{ margin: 0 0 18px; color: #5a6f62; font-size: 14px; }}
    pre {{
      margin: 0;
      min-height: 180px;
      padding: 16px;
      background: #0f1f17;
      color: #d9f2e3;
      border-radius: 10px;
      font-family: "Cascadia Code", Consolas, "Courier New", monospace;
      font-size: 14px;
      line-height: 1.65;
      white-space: pre-wrap;
      word-break: break-word;
      overflow-x: auto;
    }}
  </style>
</head>
<body>
  <main>
    <h1>{safe_title}</h1>
    <p class="hint">这是一个运行在浏览器里的命令行式交互页（不是按钮/表单界面）：print 结果显示在下方终端记录里，input 会弹出输入框并回显输入；点击「取消」表示输入结束。</p>
    <pre id="ya-output"></pre>
  </main>
  <script type="module">
{js}
  </script>
</body>
</html>
"""
