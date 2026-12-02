// 加载前端包，取出编辑器实际使用的 json1 OT 类型（含它注册的 rich-text 子类型）。
// 供 json1_node.js / replay_node.js 共用，避免两份加载代码不一致。
// 前端包在本 skill 的 bundle/ 目录（index.*.js、lib.*.js、chunks/*.js，从 ONES 编辑器页下载，换法见 references/protocol.md）；
// 也可以用环境变量 ONES_BUNDLE_DIR 指到别的目录。
"use strict";
const fs = require("fs");
const vm = require("vm");
const path = require("path");

const local = path.join(__dirname, "..", "bundle");
const root = fs.existsSync(local) ? local : process.env.ONES_BUNDLE_DIR;
if (!root || !fs.existsSync(root)) throw new Error("找不到前端包：" + local + "，也没有设 ONES_BUNDLE_DIR");
const modules = {};
const sandbox = {window: {webpackJsonp: {push: (args) => Object.assign(modules, args[1])}}, console, setTimeout, clearTimeout};
sandbox.self = sandbox.window;
vm.createContext(sandbox);
// 只加载注册模块表的分片（index.*.js、lib.*.js、chunks/*.js）；runtime.*.js 会去拉入口脚本，不加载
for (const f of fs.readdirSync(root).filter((f) => /^(index|lib)\..*\.js$/.test(f))) {
  vm.runInContext(fs.readFileSync(path.join(root, f), "utf8"), sandbox, {filename: f});
}
const dir = path.join(root, "chunks");
for (const f of fs.readdirSync(dir)) {
  if (f.endsWith(".js")) vm.runInContext(fs.readFileSync(path.join(dir, f), "utf8"), sandbox, {filename: f});
}
const cache = {};
function req(id) {
  if (cache[id]) return cache[id].exports;
  if (!modules[id]) throw new Error("module not found: " + id);
  const m = (cache[id] = {exports: {}});
  modules[id].call(m.exports, m, m.exports, req);
  return m.exports;
}
req.d = (exp, def) => { for (const k in def) Object.defineProperty(exp, k, {enumerable: true, get: def[k]}); };
req.r = (exp) => Object.defineProperty(exp, "__esModule", {value: true});
req.n = (m) => { const g = m && m.__esModule ? () => m["default"] : () => m; req.d(g, {a: g}); return g; };
req.o = (obj, prop, desc) => Object.defineProperty(obj, prop, desc);
req.p = "/";

const type = req("aNVa").type;
const deltaModule = req("SNEm");             // 前端包里的 quill-delta（CommonJS 导出）
const Delta = deltaModule && deltaModule.__esModule ? deltaModule.default : deltaModule;
// 照编辑器 SDK 里的定义原样注册（名字必须是 rich-text，历史 op 的文本编辑按名字引用它）
type.registerSubtype({
  name: "rich-text", uri: "http://sharejs.org/types/rich-text/v1",
  create: (e) => new Delta(e),
  apply: (e, t) => new Delta(e).compose(new Delta(t)).ops,
  compose: (e, t) => new Delta(e).compose(new Delta(t)).ops,
  diff: (e, t) => new Delta(e).diff(new Delta(t)).ops,
  transform: (e, t, n) => new Delta(t).transform(new Delta(e), "left" === n).ops,
  transformCursor: (e, t, n) => t.transformPosition(e, !n),
  normalize: (e) => e,
});

module.exports = {type, req};
