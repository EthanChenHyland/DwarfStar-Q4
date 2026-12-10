// Model-free M13 fixture (run by tests/test_m13_telemetry.py with Bun): Q4's real agent transport (acp/transport.ts)
// streams synthetic Splash responses from a fake server through Oh My Pi's real parser, and the inference_request
// receipts it sends are caught on a loopback UDP port of this process. Prints one JSON object of scalar results.
import dgram from 'node:dgram';

const received:any[]=[];
const socket=dgram.createSocket('udp4');
socket.on('message',(m)=>{try{received.push(JSON.parse(String(m)));}catch{received.push({unparsable:true});}});
await new Promise<void>((r)=>socket.bind(0,'127.0.0.1',()=>r()));
process.env.DSQ4_TELEMETRY_PORT=String((socket.address() as any).port);
process.env.DSQ4_TELEMETRY='1';
process.env.DSQ4_PROFILE_ID='qwen4-low';
const {guardedStream,API}=await import('../../acp/transport.ts');
const {Latency}=await import('../../acp/latency.ts');
const {GUARD_DEFAULTS}=await import('../../acp/repetition-guard.ts');
const {absorb,requestFacts,outcome}=await import('../../acp/inference-receipt.ts');

const SECRET='PROMPT-SECRET-7f3a';
const sse=(v:any)=>'data: '+JSON.stringify(v)+'\n\n';
const chunk=(delta:any,finish:any=null,extra:any={})=>sse({id:'x',object:'chat.completion.chunk',choices:[{index:0,delta,finish_reason:finish}],...extra});
const TIMINGS={prompt_n:1200,prompt_ms:410.5,prompt_per_second:301.2,predicted_n:200,predicted_ms:1800.25,predicted_per_second:111.1,cache_n:1024,draft_n:300,draft_n_accepted:160};
const USAGE={prompt_tokens:1200,completion_tokens:200,total_tokens:1400,prompt_tokens_details:{cached_tokens:1024,prefix_tokens:1024,state_source:'memory',lost_state:false,reuse_end:'prefix_end',reuse_end_tokens:1024},completion_tokens_details:{reasoning_tokens:40}};
const METRICS={prefill:{tokens:176},decode:{tokens:199},request_latency:{start_to_first_token_ms:410.5,first_token_to_done_ms:1800.25,wall_ms:2211.4,ttft_ms:411.0,queue_to_start_ms:0.4},cache:{status:'hit',matched_tokens:1024},speculation:{drafted_tokens:300,accepted_draft_tokens:160,cycles:40}};

function stream(kind:string){
 const out:string[]=[];
 if(kind==='normal'||kind==='old'||kind==='malformed'){
  out.push(chunk({reasoning_content:'thinking about '+SECRET}));
  out.push(chunk({content:'Here is the answer: '+SECRET}));
  if(kind==='malformed')out.push('data: {"timings": [not json\n\n');
  out.push(chunk({},'stop',kind==='old'?{}:{timings:TIMINGS}));
  out.push(sse({id:'x',object:'chat.completion.chunk',choices:[],usage:USAGE,...(kind==='old'?{}:{metrics:METRICS})}));
 }
 if(kind==='tool'){
  out.push(chunk({tool_calls:[{index:0,id:'call_1',type:'function',function:{name:'write',arguments:''}}]}));
  out.push(chunk({tool_calls:[{index:0,function:{arguments:JSON.stringify({path:'secret/'+SECRET+'.py',content:SECRET})}}]}));
  out.push(chunk({},'tool_calls',{timings:TIMINGS}));
  out.push(sse({id:'x',object:'chat.completion.chunk',choices:[],usage:USAGE,metrics:METRICS}));
 }
 if(kind==='loop'){
  const para='I will now add the coupon support to the pricing module and then run the tests again to check the result carefully. ';
  for(let i=0;i<400;i++)out.push(chunk({content:para}));
  out.push(chunk({},'stop',{timings:TIMINGS}));
 }
 out.push('data: [DONE]\n\n');
 return out;
}

async function run(kind:string){
 const enc=new TextEncoder(),events=stream(kind);let sent=0;
 const fetch=async(_url:any,_init:any)=>{
  const body=new ReadableStream({pull(c){if(sent>=events.length){c.close();return;}c.enqueue(enc.encode(events[sent++]));}});
  return new Response(body,{status:200,headers:{'content-type':'text/event-stream'}});};
 const model={id:'qwen4-35b-a3b',name:'fixture',provider:'dsq4-local',api:API,baseUrl:'http://127.0.0.1:9/v1',reasoning:true,thinking:{mode:'effort',efforts:['low'],defaultLevel:'low'},
  input:['text'],contextWindow:131072,maxTokens:32768,cost:{input:0,output:0,cacheRead:0,cacheWrite:0},
  compat:{supportsReasoningEffort:true,reasoningContentField:'reasoning_content',replayReasoningContent:true,supportsDeveloperRole:false,thinkingFormat:'qwen-chat-template',qwenTemplateReasoningEffort:true,
   extraBody:{reasoning_effort:'low',chat_template_kwargs:{enable_thinking:true,reasoning_effort:'low'},thinking_token_budget:24576}}};
 const context={systemPrompt:'fixture',messages:[{role:'user',content:SECRET,timestamp:0}],tools:[{name:'write',description:'Write a file',parameters:{type:'object',properties:{path:{type:'string'},content:{type:'string'}},required:['path','content']}}]};
 const before=received.length;
 const s=guardedStream(model,context,{reasoning:'low',apiKey:'none'},new Latency({enabled:false}),{fetch,guard:GUARD_DEFAULTS,recordGuard:()=>{},recoveryEnabled:false});
 let terminal:any=null;for await(const e of s){if(e.type==='done'||e.type==='error')terminal=e;}
 await new Promise((r)=>setTimeout(r,150));
 return {terminal:terminal?.type,stop_reason:(terminal?.message??terminal?.error)?.stopReason??null,receipts:received.slice(before)};
}

const result:any={};
for(const kind of ['normal','tool','old','malformed','loop'])result[kind]=await run(kind);
// The receiver goes away: the request must finish the same way, with nothing to catch its datagram.
socket.close();
result.no_receiver=await run('normal');
result.units={
 absorb_text_only:absorb(null,{choices:[{delta:{content:SECRET}}]}),
 absorb_bad_types:absorb(null,{timings:{prompt_ms:'12',draft_n:-1,draft_n_accepted:Infinity,predicted_ms:null}}),
 facts:requestFacts(JSON.stringify({reasoning_effort:'high',messages:[{role:'user',content:[{type:'text',text:SECRET},{type:'image_url',image_url:{url:'data:image/png;base64,AAAA'}},{type:'image_url',image_url:{url:'data:image/png;base64,BBBB'}}]}]})),
 facts_unknown_effort:requestFacts('{"reasoning_effort":"'+SECRET.toLowerCase()+'"}'),
 facts_not_string:requestFacts(undefined),
 outcomes:[outcome('stop',null),outcome('length',null),outcome('tool_calls',null),outcome('weird',null),outcome('stop','MODEL_REPETITION'),outcome('stop','MODEL_STREAM_INTERRUPTED')],
};
result.secret_anywhere=JSON.stringify([result.normal.receipts,result.tool.receipts,result.old.receipts,result.malformed.receipts,result.loop.receipts,result.units.absorb_text_only,result.units.facts]).includes(SECRET);
console.log(JSON.stringify(result));
process.exit(0);
