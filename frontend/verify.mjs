// Compare the compiled scripts in memory with the files the wheel will ship.
// This also works in a source archive, without Git or a writable checkout.
import {readFileSync, readdirSync} from "node:fs";
import {basename, dirname, join} from "node:path";
import {fileURLToPath} from "node:url";
import ts from "typescript";

const root=dirname(fileURLToPath(import.meta.url));
const file=join(root,"tsconfig.json");
const config=ts.readConfigFile(file,ts.sys.readFile);
const fail=items=>{
  throw new Error(ts.formatDiagnosticsWithColorAndContext(items,{
    getCanonicalFileName:n=>n, getCurrentDirectory:()=>root, getNewLine:()=>"\n"
  }));
};
if(config.error)fail([config.error]);
const parsed=ts.parseJsonConfigFileContent(config.config,ts.sys,root);
if(parsed.errors.length)fail(parsed.errors);
const compiled=new Map();
const program=ts.createProgram(parsed.fileNames,parsed.options);
const result=program.emit(undefined,(path,source)=>compiled.set(basename(path),source));
if(result.emitSkipped || result.diagnostics.length)fail(result.diagnostics);
const out=parsed.options.outDir;
const assets=readdirSync(out).filter(name=>name.endsWith(".js"));
const changed=[...new Set([...assets,...compiled.keys()])].filter(name=>
  !assets.includes(name) || readFileSync(join(out,name),"utf8")!==compiled.get(name));
if(!compiled.size || changed.length)throw new Error("Rebuild the reader with npm run build. Check "+changed.join(", "));
console.log(compiled.size+" scripts match the TypeScript sources.");
