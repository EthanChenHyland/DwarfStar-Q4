// Model-free M12 fixture for whole-file writes (run by tests/test_m12_correctness.py with Bun).
// Each case puts an original file in a temporary workspace and passes a model-style full rewrite (the content with
// one line changed, its final newline as the model wrote it) through the agent extension's own tool_call handlers
// (agent-tools/extension.ts, loaded with a stub Oh My Pi API), then writes the resulting content the way the write
// tool does. Prints one JSON object: per case, the resulting bytes (base64) and whether the input was revised.
import {mkdtempSync,writeFileSync,readFileSync,mkdirSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

// The extension reads its profile from the instance root at load: give it a minimal one.
const instance=mkdtempSync(join(tmpdir(),'dsq4-m12-instance-'));
mkdirSync(join(instance,'acp'));
writeFileSync(join(instance,'acp/profiles.json'),JSON.stringify({default:'fixture',profiles:{fixture:{features:{}}}}));
process.env.DSQ4_INSTANCE=instance;process.env.DSQ4_PROFILE_ID='fixture';
const handlers:Record<string,Function[]>={};
const pi={on:(name:string,fn:Function)=>{(handlers[name]??=[]).push(fn);},registerTool:()=>{}};
const extension=(await import('../../agent-tools/extension.ts')).default;
extension(pi);

const space=mkdtempSync(join(tmpdir(),'dsq4-m12-newline-'));
async function call(toolName:string,input:any){
 let revised:any;
 for(const fn of handlers.tool_call??[]){const r=await fn({type:'tool_call',toolName,toolCallId:'t',input},{cwd:space});if(r?.block)return {blocked:true};if(r?.input)revised=r.input;}
 return {revised};
}
const cases:Record<string,{original?:string|Uint8Array,content:string,path?:string,tool?:string}>={
 lf_with_newline:{original:'a = 1\nb = 2\nc = 3\n',content:'a = 1\nb = 20\nc = 3'},
 lf_without_newline:{original:'a = 1\nb = 2\nc = 3',content:'a = 1\nb = 20\nc = 3'},
 one_trailing_blank_line:{original:'a = 1\nb = 2\n\n',content:'a = 1\nb = 20\n'},
 one_trailing_blank_line_dropped:{original:'a = 1\nb = 2\n\n',content:'a = 1\nb = 20'},
 two_trailing_blank_lines_dropped:{original:'a = 1\nb = 2\n\n\n',content:'a = 1\nb = 20'},
 crlf_blank_line_dropped:{original:'a = 1\r\nb = 2\r\n\r\n',content:'a = 1\r\nb = 20'},
 blank_lines_only:{original:'\n\n',content:'x'},
 crlf_with_newline:{original:'a = 1\r\nb = 2\r\n',content:'a = 1\r\nb = 20'},
 crlf_file_lf_content:{original:'a = 1\r\nb = 2\r\n',content:'a = 1\nb = 20'},
 empty_file:{original:'',content:'a = 1'},
 one_line_with_newline:{original:'x\n',content:'y'},
 one_line_without_newline:{original:'x',content:'y'},
 only_newline:{original:'\n',content:'y'},
 new_file:{content:'a = 1\nb = 2'},
 new_file_with_newline:{content:'a = 1\nb = 2\n'},
 binary:{original:new Uint8Array([0x89,0x50,0x00,0x47,0x0a]),content:'text'},
 content_keeps_its_newline:{original:'a\nb\n',content:'a\nc\n'},
 content_adds_blank_lines:{original:'a\nb\n',content:'a\nc\n\n'},
 empty_content:{original:'a\nb\n',content:''},
 subdirectory:{original:'k: 1\n',content:'k: 2',path:'conf/settings.yml'},
 url_target:{original:'a\n',content:'b',path:'local://plan.md'},
 edit_tool_untouched:{original:'a\nb\n',content:'b',tool:'edit'},
};
// Extra cases (the M11 fixtures) from a JSON file named on the command line: {name: {original, content}}.
if(process.argv[2])Object.assign(cases,JSON.parse(readFileSync(process.argv[2],'utf8')));
const out:Record<string,any>={};
for(const [name,c] of Object.entries(cases)){
 const rel=c.path??(name+'.txt');const file=join(space,rel.includes('://')?name+'.txt':rel);
 mkdirSync(join(file,'..'),{recursive:true});
 if(c.original!==undefined)writeFileSync(file,c.original);
 const input=c.tool==='edit'?{path:rel,old_text:'a',new_text:c.content}:{path:rel,content:c.content};
 const r=await call(c.tool??'write',input);
 const content=(r.revised??input).content??c.content;
 if(c.tool!=='edit'&&!rel.includes('://'))writeFileSync(file,content);
 out[name]={revised:r.revised!==undefined,blocked:!!r.blocked,bytes:Buffer.from(c.tool==='edit'||rel.includes('://')?content:readFileSync(file)).toString('base64')};
}
rmSync(space,{recursive:true,force:true});rmSync(instance,{recursive:true,force:true});
console.log(JSON.stringify(out));
