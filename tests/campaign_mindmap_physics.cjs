/* Optional deterministic physics/model check; no network or DOM needed. */
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const dir = path.join(__dirname, "..", "direct_module", "static");
const dataScript = fs.readFileSync(path.join(dir, "campaign-mindmap-data.js"), "utf8");
let physics = fs.readFileSync(path.join(dir, "campaign-mindmap.js"), "utf8").split("function esc(")[0];
physics=physics.replace(
  "const viewport=document.getElementById('viewport'),nodesLayer=document.getElementById('nodes'),svg=document.getElementById('edges');",
  "const viewport={getBoundingClientRect:()=>({width:1440,height:920})};"
);
const checks = [
"assert.equal(data.children.length,4);",
"assert.equal(data.children.filter(c=>c.type==='actual').length,3);",
"assert.equal(data.children.flatMap(c=>c.children).length,5);",
"const p=JSON.parse(JSON.stringify(demoPackage));p.campaigns.pop();",
"assert.ok(fromPackage(p).children.every(c=>c.type==='plan'));",
"p.campaigns[0].groups[0].ads[0].landing_url='javascript:alert(1)';",
"assert.throws(()=>fromPackage(p),/HTTPS/);",
"assert.throws(()=>fromPackage({schema_version:2,mode:'preview_only'}));",
"byId.forEach(n=>{if(n.children.length)opened.add(n.id)});collect();settle(150);",
"function maxOverlap(){let max=0;for(let i=0;i<visible.length;i++)for(let j=i+1;j<visible.length;j++){let a=bodies.get(visible[i].id),b=bodies.get(visible[j].id);max=Math.max(max,collisionDistance(a,b)-Math.hypot(a.x-b.x,a.y-b.y))}return max}",
"assert.ok(maxOverlap()<.5);",
"let pinned=bodies.get('c-0'),before={x:pinned.x,y:pinned.y};pins.add('c-0');",
"let moved=bodies.get('c-2');drag={id:'c-2',active:true};moved.x=pinned.x;moved.y=pinned.y;",
"stepPhysics(.85);settle(80);",
"assert.equal(pinned.x,before.x);assert.equal(pinned.y,before.y);",
"assert.ok(maxOverlap()<.5);",
"assert.ok(Math.hypot(pinned.x-moved.x,pinned.y-moved.y)>=collisionDistance(pinned,moved)-.1);",
"console.log('PASS model, 71 nodes, pinned/drag collisions');"
].join("\n");
vm.runInNewContext(dataScript + "\n" + physics + "\n" + checks, {assert,console,URL});
