// Model-free M7 fixture for the repetition guard (run by tests/test_output_guard.py with Bun).
// Deterministic synthetic streams, no model and no network: each stream is fed to the guard directly, and the same
// stream is served as Server-Sent Events by a fake Splash to Q4's real agent transport (acp/transport.ts) through
// Oh My Pi's real OpenAI-compatible parser. Prints one JSON object of scalar results.
import {RepetitionGuard,GUARD_DEFAULTS} from '../../acp/repetition-guard.ts';
import {guardedStream,API} from '../../acp/transport.ts';
import {Latency} from '../../acp/latency.ts';

let seed=7;const rand=()=>{seed=(seed*1103515245+12345)%2147483648;return seed/2147483648;};
const pick=<T>(a:T[])=>a[Math.floor(rand()*a.length)];
// Chunk text the way a server streams it: a few characters to a few words at a time, often splitting a word.
const chunks=(text:string)=>{const out:string[]=[];let i=0;while(i<text.length){const n=1+Math.floor(rand()*24);out.push(text.slice(i,i+n));i+=n;}return out;};
const nouns=['order','ledger','stock','price','coupon','cache','event','snapshot','balance','report','invoice','refund','queue','batch','metric'];
const verbs=['compute','load','apply','check','merge','render','record','restore','split','validate','fetch','update','reserve','cancel'];

// A. Normal long code output: a long Python module built from the same few templates, as real code is.
function code(words:number){
 const lines:string[]=['import json','from decimal import Decimal',''];let n=0,count=()=>lines.join(' ').split(/\s+/).length;
 while(count()<words){const v=pick(verbs),o=pick(nouns),k=n++;
  lines.push(`def ${v}_${o}_${k}(items, limit=${10+k%37}, *, strict=${k%2?'True':'False'}):`,`    """${v[0].toUpperCase()+v.slice(1)} the ${o} records (case ${k})."""`,
   `    result = []`,`    for index, item in enumerate(items):`,`        if index >= limit:`,`            break`,
   `        value = item.get("${o}_${k%11}", ${k%5})`,`        if strict and value is None:`,`            raise ValueError("missing ${o} in item %d" % index)`,
   `        result.append(Decimal(value) * ${1+k%9})`,`    return result`,'');
  if(k%7===0)lines.push(`class ${o[0].toUpperCase()+o.slice(1)}${k}Test(unittest.TestCase):`,`    def test_${v}_${k}(self):`,`        self.assertEqual(${v}_${o}_${k}([], limit=${k}), [])`,'');}
 return lines.join('\n');
}
// B. Repetitive but legitimate structured data: JSON records, a results table, unittest output and a log excerpt.
function structured(){
 const rec=Array.from({length:450},(_,i)=>`{"id": ${1000+i}, "sku": "SKU-${(i*37)%997}", "status": "${i%9?'ok':'retry'}", "qty": ${i%13}, "warehouse": "W${i%4}"}`);
 const table=['| test | module | result | time |','|---|---|---|---|',...Array.from({length:320},(_,i)=>`| test_${pick(verbs)}_${pick(nouns)}_${i} | tests.test_${pick(nouns)} | ok | 0.0${i%10}s |`)];
 const unit=Array.from({length:260},(_,i)=>`test_${pick(verbs)}_${i} (tests.test_${pick(nouns)}.${pick(nouns)}Tests) ... ok`);
 const log=Array.from({length:220},(_,i)=>`2026-12-06 19:${String(10+Math.floor(i/60)).padStart(2,'0')}:${String(i%60).padStart(2,'0')} INFO worker-${i%3} processed batch ${4000+i} in ${(i*7)%93} ms`);
 const block='The three failing tests share one cause: the discount applies only above the threshold, while the tests expect it at the threshold.';
 return ['```json','[',rec.join(',\n'),']','```','',table.join('\n'),'',unit.join('\n'),'',log.join('\n'),'','Repeated on purpose, as a summary may quote it:',block,block,block].join('\n');
}
// Diverse reasoning-like prose (never repeats a 12-word span by construction of random choices).
function prose(words:number){const out:string[]=[];const s=['I should','Next I will','The test expects','Looking at','That means','So the fix is to','Before editing, check','The helper','It seems','Then'];
 while(out.length<words){out.push(pick(s),pick(verbs),'the',pick(nouns),'for',`case ${Math.floor(rand()*5000)}`,'because',pick(nouns),pick(['changes','stays','fails','passes','rounds','overflows']),'when',pick(nouns),`is ${Math.floor(rand()*900)}.`);}return out.join(' ');}
// C. Pathological repeated paragraphs in the visible reply.
const PARA='I will now add the coupon support to the pricing module. The coupon SAVE5 takes five percent off the subtotal after the bulk discount and before tax, rounded down to the cent, and any other coupon raises a ValueError. After that I will thread the parameter through total_cents and add tests for both cases, then run the whole suite to make sure everything passes.';
const repeatedParagraphs=()=>Array.from({length:90},()=>PARA).join('\n\n');
// D. Repeated reasoning-like chunks: real-looking reasoning, then a loop of a few variants, as in M6.
function reasoningLoop(){const variants=[0,1,2,3,4].map(i=>`Wait, let me re-check the rounding. The subtotal after the bulk discount is ${900+i} cents, five percent of that is ${45+i}, so the total before tax is ${855+i}. Actually, I need to double check whether the discount applies at the threshold or above it, because the test uses exactly ten units. Let me look at the pricing function again.`);
 const loop:string[]=[];for(let i=0;i<120;i++)loop.push(variants[i%5]);return prose(3500)+'\n\n'+loop.join('\n\n');}

function direct(channel:'reasoning'|'content',text:string){const g=new RepetitionGuard(GUARD_DEFAULTS);let trip=null,fed=0;for(const c of chunks(text)){fed+=c.length;trip=g.feed(channel,c);if(trip)break;}return {tripped:!!trip,trip,chars_fed:fed,chars_total:text.length,summary:g.summary()};}

// The same streams through the agent transport.
const sse=(o:any)=>`data: ${JSON.stringify(o)}\n\n`;
const chunk=(delta:any,finish:any=null)=>sse({id:'chatcmpl-fixture',object:'chat.completion.chunk',created:0,model:'qwen4-35b-a3b',choices:[{index:0,delta,finish_reason:finish}]});
function events(parts:{reasoning?:string,content?:string,tool?:{name:string,args:string}}){
 const out:string[]=[chunk({role:'assistant'})];
 for(const c of chunks(parts.reasoning??''))out.push(chunk({reasoning_content:c}));
 for(const c of chunks(parts.content??''))out.push(chunk({content:c}));
 if(parts.tool){out.push(chunk({tool_calls:[{index:0,id:'call_fixture_0',type:'function',function:{name:parts.tool.name,arguments:''}}]}));
  for(const c of chunks(parts.tool.args))out.push(chunk({tool_calls:[{index:0,function:{arguments:c}}]}));}
 out.push(chunk({},parts.tool?'tool_calls':'stop'));
 out.push(sse({id:'chatcmpl-fixture',object:'chat.completion.chunk',choices:[],usage:{prompt_tokens:100,completion_tokens:1000,total_tokens:1100}}));
 out.push('data: [DONE]\n\n');return out;
}
async function transport(parts:any){
 const enc=new TextEncoder(),stream=events(parts);let sent=0,cancelled=false,request:any=null;const recorded:any[]=[];
 const fetch=async(_url:any,init:any)=>{request=JSON.parse(init.body);
  const body=new ReadableStream({pull(c){if(sent>=stream.length){c.close();return;}c.enqueue(enc.encode(stream[sent++]));},cancel(){cancelled=true;}});
  return new Response(body,{status:200,headers:{'content-type':'text/event-stream'}});};
 const model={id:'qwen4-35b-a3b',name:'Qwen4 fixture',provider:'dsq4-local',api:API,baseUrl:'http://127.0.0.1:9/v1',reasoning:true,thinking:{mode:'effort',efforts:['low'],defaultLevel:'low'},
  input:['text'],contextWindow:131072,maxTokens:32768,cost:{input:0,output:0,cacheRead:0,cacheWrite:0},
  compat:{supportsReasoningEffort:true,reasoningContentField:'reasoning_content',replayReasoningContent:true,supportsDeveloperRole:false,thinkingFormat:'qwen-chat-template',qwenTemplateReasoningEffort:true,
   extraBody:{reasoning_effort:'low',chat_template_kwargs:{enable_thinking:true,reasoning_effort:'low'},thinking_token_budget:24576}}};
 const context={systemPrompt:'fixture',messages:[{role:'user',content:'fixture',timestamp:0}],tools:[{name:'write',description:'Write a file',parameters:{type:'object',properties:{path:{type:'string'},content:{type:'string'}},required:['path','content']}}]};
 const s=guardedStream(model,context,{reasoning:'low',apiKey:'none'},new Latency({enabled:false}),{fetch,guard:GUARD_DEFAULTS,recordGuard:(t:any)=>recorded.push(t),recoveryEnabled:false});
 let terminal:any=null;for await(const e of s){if(e.type==='done'||e.type==='error'){terminal=e;}}
 const m=terminal.type==='done'?terminal.message:terminal.error;
 const calls=(m.content??[]).filter((b:any)=>b.type==='toolCall');
 return {terminal:terminal.type,stop_reason:m.stopReason,error:m.errorMessage??null,content_types:(m.content??[]).map((b:any)=>b.type),
  tool_calls:calls.map((c:any)=>({name:c.name,arguments:c.arguments})),chunks_sent:sent,chunks_total:stream.length,upstream_cancelled:cancelled,recorded,
  request:{max_tokens:request?.max_tokens??request?.max_completion_tokens??null,thinking_token_budget:request?.thinking_token_budget??null}};
}

const A=code(9000),B=structured(),C=repeatedParagraphs(),D=reasoningLoop();
// E: a tool call whose arguments are a large, highly repetitive file, after ordinary reasoning; and the same tool
// call after reasoning that is itself repetitive but stays under the guard's minimum (the call must still be whole).
const fileBody=Array.from({length:1500},()=>'assert compute(1) == 1  # same line on purpose').join('\n');
const E={reasoning:prose(1500),tool:{name:'write',args:JSON.stringify({path:'tests/test_fill.py',content:fileBody})}};
const E2={reasoning:Array.from({length:12},()=>PARA).join('\n'),tool:{name:'write',args:JSON.stringify({path:'notes.txt',content:C})}};
const result:any={direct:{
  A_code_content:direct('content',A),A_code_reasoning:direct('reasoning',A),B_structured_content:direct('content',B),
  C_repeated_paragraphs:direct('content',C),D_reasoning_loop:direct('reasoning',D)},
 words:{A:A.split(/\s+/).length,B:B.split(/\s+/).length,C:C.split(/\s+/).length,D:D.split(/\s+/).length}};
result.transport={A:await transport({content:A}),B:await transport({content:B}),C:await transport({content:C}),D:await transport({reasoning:D}),E:await transport(E),E2:await transport(E2),
 // D followed by a tool call: the guard stops during the reasoning, before any call exists.
 D_then_tool:await transport({reasoning:D,tool:E.tool})};
result.e_arguments_exact={E:JSON.stringify(result.transport.E.tool_calls[0]?.arguments)===E.tool.args,E2:JSON.stringify(result.transport.E2.tool_calls[0]?.arguments)===E2.tool.args};
// Keep the output scalar: argument sizes, not arguments.
for(const r of Object.values(result.transport) as any[])r.tool_calls=r.tool_calls.map((c:any)=>({name:c.name,argument_chars:JSON.stringify(c.arguments).length}));
console.log(JSON.stringify(result));
