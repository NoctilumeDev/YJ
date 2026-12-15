// Exercise the packaged pure text conversion without a DOM or a live dossier.
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";
import {strict as assert} from "node:assert";
import {test} from "node:test";

const source=readFileSync(new URL("../src/yanji/inspection/web/checks.js",import.meta.url),"utf8");
const read=runInNewContext(source+"\nexactRows");
const raw='[[10000000000000000,10000000000000001],[1.0,1.0000000000000001],[null,"null"],[true,"true"],[-0,0]]';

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
test("a reader without source tokens falls back to the original",()=>{
  const legacy={parse:(text,cb)=>JSON.parse(text,(key,value)=>cb(key,value))};
  const legacyRead=runInNewContext(source+"\nexactRows",{JSON:legacy});
  assert.equal(legacyRead(raw,5),null);
});
test("never invent columns for ragged or incomplete rows",()=>{
  for(const text of ["[]","[false]","[[]]","[[0],[1,2]]","[[{}]]","[[0,1,2,3,4]]","[[1]","[[[2]]]"])
    assert.equal(read(text,text.includes("],[")?2:1),null,text);
  assert.equal(read(raw,6),null);
});
