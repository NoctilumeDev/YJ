// Exercise the packaged pure text conversion without a DOM or a live dossier.
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";
import {strict as assert} from "node:assert";
import {test} from "node:test";

const source=readFileSync(new URL("../src/yanji/inspection/web/checks.js",import.meta.url),"utf8");
const read=runInNewContext(source+"\nexactRows");
const files=readFileSync(new URL("../src/yanji/inspection/web/files.js",import.meta.url),"utf8");
const format=runInNewContext(files+"\nreadableJSON");
const raw='[[10000000000000000,10000000000000001],[1.0,1.0000000000000001],[null,"null"],[true,"true"],[-0,0]]';

function comparisonRows(check, paths, language) {
  const element=(className,...children)=>({className,children:children.filter(x=>x!=null),dataset:{},
    append(...items){this.children.push(...items.filter(x=>x!=null));}});
  const render=runInNewContext(source+"\ncomparedFields",{
    t:(zh,en)=>language==="zh"?zh:en,unknown:()=>"UNKNOWN",previews:{},
    div:element,span:element,code:text=>element("code",text),icon:()=>element("icon"),
    btn:(_title,cls,_click,...children)=>element(cls,...children),
    tool:(_icon,label)=>element("tool",label),findOwned:()=>undefined,issues:()=>[],
    count:(value,_zh,en)=>value+" "+en,focusRule:()=>{},
  });
  const rules=paths.map((path,i)=>({id:"rule-"+i,statement:path,pointer:"/rule_results/"+i,
    left:{check_id:"retry",path,reported:"1",observed:"1",adopted:"1",binding:"linked",validity:true},
    right:{literal:"1"}}));
  return render({kind:"attempt",rules,records:[],handoffs:[]},check).children;
}
function gaps(row) {
  return row.children.filter(x=>x.className==="warning source-gap").map(x=>x.children.join(""));
}
for(const language of ["zh","en"]) {
  test("partial original comparisons stay field-specific in "+language,()=>{
    const binding={fact:"notifications",file:"readback.json",pointer:"/notifications",compare:"array_length"};
    const check={check_id:"retry",adapter:"command",reply:"linked",source_requirements:[binding],
      raw_checks:[{...binding,status:"match",source_length:1}]};
    const before=JSON.stringify(check);
    const rows=comparisonRows(check,["/facts/orders","/facts/notifications"],language);
    assert.deepEqual(gaps(rows[0]),[language==="zh"?"本字段未指定原件自动核对。":"No automatic original comparison for this field."]);
    assert.deepEqual(gaps(rows[1]),[]);
    assert.equal(JSON.stringify(check),before);
  });
  test("undeclared, missing-record and unknown requirements remain distinct in "+language,()=>{
    const check={check_id:"retry",adapter:"command",reply:"linked"};
    const states=[[],[{fact:"orders"}],undefined];
    const expected=language==="zh"?["本字段未指定原件自动核对。","未见本字段的原件核对记录。","原件核对要求待核实。"]:
      ["No automatic original comparison for this field.","No original-comparison record for this field.","Original-comparison requirements are unverified."];
    states.forEach((source_requirements,i)=>{
      const [row]=comparisonRows({...check,source_requirements},["/facts/orders"],language);
      assert.deepEqual(gaps(row),[expected[i]]);
    });
  });
}

test("raw cells retain the distinctions the source text supports",()=>{
  const result=read(raw,5);
  if(!JSON.parse("1",(_k,_v,ctx)=>ctx?.source)) {
    assert.equal(result,null);
    return;
  }
  assert.deepEqual(Array.from(result,row=>Array.from(row)),[
    ["10000000000000000","10000000000000001"],
    ["1.0","1.0000000000000001"],
    ["null",'"null"'],["true",'"true"'],["-0","0"]
  ]);
});
test("spacing keeps every non-whitespace token, including commas and escapes inside strings",()=>{
  const input=String.raw`{"fact":"x, [a] \" , : { } \\ \u4e00","rows":${raw},"unit":0.50e-0001,"list":[],"dup":1,"dup":2}`;
  const formatted=format(input);
  assert.ok(formatted.includes("\n"));
  assert.equal(formatted.replace(/\n */g,"").replace(/": /g,'":'),input);
  assert.match(formatted,/1\.0000000000000001/);
  for(const skipped of ['[invalid]','[]','[ \n1]','null','[[1,]',"[".repeat(50)+"1"+"]".repeat(50)])
    assert.equal(format(skipped),null);
});
test("a reader without source tokens falls back to the original",()=>{
  const legacy={parse:(text,cb)=>JSON.parse(text,(key,value)=>cb(key,value))};
  const legacyRead=runInNewContext(source+"\nexactRows",{JSON:legacy});
  assert.equal(legacyRead(raw,5),null);
});
test("compare only unambiguous uses under the same contract, independent of storage order",()=>{
  const source=readFileSync(new URL("../src/yanji/inspection/web/viewer.js",import.meta.url),"utf8");
  const compare=runInNewContext(source+"\ncomparableValues",{review:{nodes:[]},document:{addEventListener(){}}});
  function run(id,value){
    return {task_id:"a",run_id:"attempt-"+id+"-id",coverage:"declared",contract_sha256:"plan",
      checks:[{check_id:"one",version:"v",configuration:"c",version_kind:"pack"}],
      rules:[{pointer:"/rules/1",id:"count",statement:"count",operator:"eq",right:{literal:"5"},
        left:{check_id:"one",path:"/facts/n",adopted:value,validity:true,binding:"linked"}}]};
  }
  const one=run(1,"10000000000000000"),two=run(2,"10000000000000001");
  const [row]=compare([two,one]);
  assert.equal(row.cells.get(1).value,"10000000000000000");
  assert.equal(row.cells.get(2).value,"10000000000000001");
  assert.equal(compare([one,run(2,"10000000000000000")]).length,0);
  for(const change of [n=>n.contract_sha256="other",n=>n.task_id="b",n=>n.coverage="partial",
      n=>n.checks[0].version="w",n=>n.checks.push(n.checks[0]),n=>n.rules[0].left.validity=false,
      n=>n.rules[0].left.binding="unresolved",n=>n.rules[0].left.path="/facts/q",n=>n.rules=[],
      n=>n.rules.push(n.rules[0]),n=>n.run_id=one.run_id]){
    const changed=structuredClone(two);
    change(changed);
    assert.equal(compare([one,changed]).length,0);
  }
});
test("never invent columns for ragged or incomplete rows",()=>{
  for(const text of ["[]","[false]","[[]]","[[0],[1,2]]","[[{}]]","[[0,1,2,3,4]]","[[1]","[[[2]]]"])
    assert.equal(read(text,text.includes("],[")?2:1),null,text);
  assert.equal(read(raw,6),null);
});
