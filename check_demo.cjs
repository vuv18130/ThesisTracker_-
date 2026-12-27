// Test the bundled V4 replay using a minimal DOM, based on tests/test_demo_dom.cjs.
const vm=require('node:vm'), assert=require('node:assert/strict'), fs=require('node:fs'), path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'ThesisTracker_寒武纪离线证据回放.html'),'utf8');
class Element {
 constructor(tag){this.tagName=tag;this.children=[];this.style={setProperty(k,v){this[k]=v}};this.attrs={};this.textContent='';}
 append(...xs){this.children.push(...xs)}
 replaceChildren(...xs){this.children=xs}
 setAttribute(k,v){this.attrs[k]=v}
}
const items=new Map();
for(const m of source.matchAll(/<([A-Za-z0-9]+)[^>]*\bid="([A-Za-z0-9_-]+)"[^>]*>/g))items.set(m[2],new Element(m[1]));
const el=id=>items.get(id);
el('data').textContent=source.split('id="data">')[1].split('</script>')[0];
const cases=JSON.parse(el('data').textContent);
const code=source.split('<script>')[1].split('</script>')[0];
vm.runInNewContext(code,{document:{createElement:t=>new Element(t),getElementById:el}},{timeout:2000});
assert.equal(cases.length,2);
cases.forEach((c,k)=>{
 el('tabs').children[k].onclick();
 assert.equal(el('claim').textContent,c.claim);
 for(let j=0;j<c.history.length;j++){
  const row=c.history[j];
  assert.equal(el('outcome').hidden,true);
  assert.equal(el('prob').textContent,Math.round(row.prob*100)+'%');
  assert.equal(el('reason').textContent,row.reason);
  assert.ok(el('sources').children.length>0);
  assert.equal(el('reveal').hidden,j!==c.history.length-1);
  if(j<c.history.length-1)el('next').onclick();
 }
 el('reveal').onclick();
 assert.equal(el('outcome').hidden,false);
 assert.ok(el('resultText').textContent.includes(['0.0100','0.7225'][k]));
 console.log(c.id,c.history.length,'states checked',el('resultText').textContent);
 el('timeline').children[0].onclick();
 assert.equal(el('outcome').hidden,true);
});
