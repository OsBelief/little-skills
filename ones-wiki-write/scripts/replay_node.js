"use strict";
const fs = require("fs");
const {type} = require("./json1_loader.js");

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const out = {tables: [], cells: []};
try {
  let doc = input.snapshot;
  for (const op of input.ops) {
    doc = type.apply(doc, op);
    const t = doc.blocks.find((b) => b.type === "table");
    const cells = {};
    for (const comp of op) if (typeof comp[0] === "string" && !["blocks", "meta", "authors", "comments", "commentators"].includes(comp[0])) cells[comp[0]] = doc[comp[0]];
    out.tables.push(t);
    out.cells.push(cells);
  }
  out.final = doc;
  out.ok = true;
} catch (e) {
  out.ok = false;
  out.error = String(e && e.stack || e);
}
process.stdout.write(JSON.stringify(out));
