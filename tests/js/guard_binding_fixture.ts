// Model-free M18 fixture (run by tests/test_m18_swift.py with Bun): Q4's real agent extension (acp/infrastructure.ts),
// given the generated files of DSQ4_INSTANCE and the profile DSQ4_PROFILE_ID, registers its provider and handles
// session_start against a registry holding only what it registered. Prints which model the session was bound to and
// whether the extension recorded a failure.
import {installInfrastructure} from '../../acp/infrastructure.ts';
import {API} from '../../acp/transport.ts';
const handlers:any={},models:any[]=[],events:string[]=[];let bound:any=null;
const pi:any={registerProvider:(provider:string,config:any)=>{for(const m of config.models)models.push({...m,provider});},
 on:(name:string,fn:any)=>{(handlers[name]??=[]).push(fn);},setModel:async(m:any)=>{bound=m;return true;},getActiveTools:()=>[],
 registerCommand:()=>{},sendUserMessage:()=>{},sendMessage:()=>{}};
installInfrastructure(pi,{emit:(e:any)=>events.push(e?.event??'')});
const context={cwd:process.cwd(),sessionManager:{getSessionId:()=>'fixture'},modelRegistry:{find:(p:string,id:string)=>models.find(m=>m.provider===p&&m.id===id)}};
let failed='';
for(const fn of handlers.session_start??[])try{await fn({},context);}catch(error){failed=String(error);}
console.log(JSON.stringify({bound:bound?.id??null,guarded:bound?.api===API,declared:models.map(m=>m.id),failed}));
process.exit(0);
