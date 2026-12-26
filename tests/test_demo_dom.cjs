// Tiny DOM contract runner: checks the replay script's data/UI wiring without a browser dependency.
const vm=require('node:vm');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const source=fs.readFileSync(0,'utf8');
const data=source.match(/<script id="replay-data" type="application\/json">([\s\S]*?)<\/script>/)[1];
const code=source.match(/<script>\s*('use strict';[\s\S]*)<\/script>/)[1];
class Element {
 constructor(tag){this.tagName=tag;this.children=[];this.value='';this.events={};this.style={};this.attrs={};this.textContent='';}
 append(...xs){this.children.push(...xs)}
 replaceChildren(...xs){this.children=xs;if(this.tagName==='select'&&xs.length)this.value=xs[0].value;}
 setAttribute(k,v){this.attrs[k]=v}
 addEventListener(k,cb){this.events[k]=cb}
 get deep(){return this.textContent+this.children.map(x=>x.deep).join(' ');}
}
const entries=new Map();
const el=id=>entries.get(id)||new Element('unbound');
for(const m of source.matchAll(/<([A-Za-z0-9]+)[^>]*\bid="([A-Za-z0-9_-]+)"[^>]*>/g))entries.set(m[2],new Element(m[1]));
el('category').value='fundamental';
el('window').value='latest';
el('replay-data').textContent=data;
const doc={createElement:t=>new Element(t),createElementNS:(_n,t)=>new Element(t),getElementById:el};
vm.runInNewContext(code,{document:doc});
assert.match(el('outcome').deep,/尚未结算|未提供/);
assert.ok(el('chart').children.length>5);
assert.ok(el('cards').children.length>0);
assert.ok(el('scores').children.length>0);
const hasLegacy=JSON.parse(data).cohorts[0].legacy;
if(hasLegacy){
 assert.match(el('scores').deep,/72 条共同可评分任务/);
 assert.match(el('scores').deep,/0\.2690/);
 assert.match(el('scores').deep,/0\.0996/);
 assert.match(el('scores').deep,/0\.1258/);
 assert.match(el('cards').deep,/60%|62%/);
 el('caseB').onclick();
 assert.match(el('caseNote').deep,/中芯国际/);
 assert.match(el('cards').deep,/12%/);
 assert.match(el('cards').deep,/45%/);
 assert.match(el('outcome').deep,/尚未结算/);
 el('reveal').onclick();
 assert.match(el('outcome').deep,/25\.59%/);
 el('window').value='30';el('window').events.change();
 assert.match(el('scores').deep,/0\.1279/);
 assert.match(el('scores').deep,/0\.1388/);
 el('category').value='market';el('category').events.change();
 assert.match(el('scores').deep,/54 条共同可评分任务/);
 assert.match(el('scores').deep,/0\.2434/);
 assert.match(el('scores').deep,/0\.2554/);
}else if(JSON.parse(data).cohorts[0].stocks['123456']){
 assert.match(el('scores').deep,/0\.0400/);
 el('reveal').onclick();
 assert.match(el('outcome').deep,/34\.10%/);
}
console.log('offline replay JavaScript DOM contract passed');
