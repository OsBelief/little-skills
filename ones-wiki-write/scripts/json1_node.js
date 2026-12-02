"use strict";
// 用前端包里的 json1 实现（编辑器自己用的那份）做离线校验。输入走 stdin（JSON），输出一行 JSON。
//   check    {ops}                       每个 op 是否合法（checkValidOp；注意它拦不住「往已有值上写」，要靠 apply）
//   apply    {snapshot, ops}             顺序回放，results 是每个 op 之后的文档
//   invert   {snapshot, op}              求逆 op（改了富文本的 op 求不了逆，返回 ok:false）
//   validate {snapshot, steps:[{op, expect}]}   逐步校验：合法 → 回放结果等于 expect → 逆 op 能回到作用前的文档
//   transform {op, against, side} / compose {ops}   冲突处理时才用得上
const fs = require("fs");
const {type} = require("./json1_loader.js");

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const mode = process.argv[2];
// 顺序无关的深比较（与 Python 里 dict == dict 的语义一致）。不能用 isDeepStrictEqual / JSON.stringify：
// 用 {r, i} 替换一个键的值会把这个键挪到对象末尾，键的先后顺序会变，但内容没变。
function same(a, b) {
  if (a === b) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const ka = Object.keys(a), kb = Object.keys(b);
  return ka.length === kb.length && ka.every((k) => Object.prototype.hasOwnProperty.call(b, k) && same(a[k], b[k]));
}
let out;
try {
  if (mode === "apply") {
    let doc = input.snapshot;
    const results = [];
    for (const op of input.ops) {
      type.checkValidOp(op);
      doc = type.apply(doc, op);
      results.push(doc);
    }
    out = {ok: true, results};
  } else if (mode === "check") {
    out = {ok: true, valid: input.ops.map((op) => { type.checkValidOp(op); return true; })};
  } else if (mode === "invert") {
    out = {ok: true, inverse: type.invertWithDoc(input.op, input.snapshot)};
  } else if (mode === "validate") {
    let doc = input.snapshot;
    const steps = [];
    for (const st of input.steps) {
      type.checkValidOp(st.op);
      const after = type.apply(doc, st.op);
      if (!same(after, st.expect)) throw new Error("json1 回放结果与预期不一致");
      const step = {applied: true, inverse: null, restored: null, invertError: ""};
      try {
        step.inverse = type.invertWithDoc(st.op, doc);
        if (!same(type.apply(after, step.inverse), doc)) throw new Error("逆 op 回不到原状");
        step.restored = true;
      } catch (e) {
        if (step.inverse !== null) throw e;              // 求出了逆 op 却回不到原状：真有问题
        step.invertError = String((e && e.message) || e).split("\n")[0];
      }
      steps.push(step);
      doc = after;
    }
    out = {ok: true, steps};
  } else if (mode === "transform") {
    out = {ok: true, result: type.transform(input.op, input.against, input.side)};
  } else if (mode === "compose") {
    out = {ok: true, result: input.ops.reduce((a, b) => type.compose(a, b))};
  } else {
    throw new Error("unknown mode " + mode);
  }
} catch (e) {
  out = {ok: false, error: String((e && e.stack) || e)};
}
process.stdout.write(JSON.stringify(out));
