// M13: one finished request's numbers as Splash reported them to this client (the stream's `timings`, `usage` and
// `metrics`), sent once to the telemetry hub as an `inference_request` event (src/dsq4/telemetry/inference.py).
// Numbers and fixed enums only: never prompt, reply or reasoning text, tool arguments, file names or image data.
// Observation only: nothing here can change, delay or fail a request.
const num=(x:any)=>typeof x==='number'&&Number.isFinite(x)&&x>=0?x:undefined;
const REUSE_ENDS=new Set(['nothing_matched','prefix_end','kv_without_state','disk_read_failed']);
const EFFORTS=new Set(['off','low','high','xhigh','none']);
const set=(out:any,key:string,value:any)=>{if(value!==undefined)out[key]=value;};

/** Fold one parsed stream chunk into the request's receipt (null until a chunk carries numbers). */
export function absorb(acc:any,v:any){
 if(!v||typeof v!=='object')return acc;
 const t=v.timings,u=v.usage,m=v.metrics;
 if(!(t&&typeof t==='object')&&!(u&&typeof u==='object')&&!(m&&typeof m==='object'))return acc;
 const out=acc??{};
 if(t&&typeof t==='object'){
  set(out,'prompt_ms',num(t.prompt_ms));set(out,'prompt_per_second',num(t.prompt_per_second));
  set(out,'predicted_ms',num(t.predicted_ms));set(out,'predicted_per_second',num(t.predicted_per_second));
  set(out,'drafted',num(t.draft_n));set(out,'accepted',num(t.draft_n_accepted));
 }
 if(u&&typeof u==='object'){
  set(out,'prompt_tokens',num(u.prompt_tokens));set(out,'output_tokens',num(u.completion_tokens));
  const d=u.prompt_tokens_details;
  if(d&&typeof d==='object'){
   set(out,'cached_tokens',num(d.cached_tokens));set(out,'prefix_tokens',num(d.prefix_tokens));set(out,'reuse_end_tokens',num(d.reuse_end_tokens));
   if(typeof d.reuse_end==='string'&&REUSE_ENDS.has(d.reuse_end))out.reuse_end=d.reuse_end;
  }
  set(out,'reasoning_tokens',num(u.completion_tokens_details?.reasoning_tokens));
 }
 if(m&&typeof m==='object'){
  const l=m.request_latency,s=m.speculation;
  if(l&&typeof l==='object'){set(out,'ttft_ms',num(l.ttft_ms));set(out,'wall_ms',num(l.wall_ms));set(out,'queue_ms',num(l.queue_to_start_ms));}
  if(s&&typeof s==='object'){set(out,'cycles',num(s.cycles));set(out,'drafted',num(s.drafted_tokens));set(out,'accepted',num(s.accepted_draft_tokens));}
 }
 return out;
}

/** What a request body says about itself, read without parsing it: how many image parts it carries and its effort. */
export function requestFacts(body:any){
 if(typeof body!=='string')return {};
 const images=(body.match(/"type"\s*:\s*"image_url"/g)??[]).length;
 const effort=/"reasoning_effort"\s*:\s*"([a-z]+)"/.exec(body)?.[1];
 return {images,...(effort&&EFFORTS.has(effort)?{effort}:{})};
}

/** How the request ended, as one of the hub's fixed outcomes. */
export function outcome(finish:any,failure:any){
 if(failure==='MODEL_REPETITION')return 'guard_stopped';
 if(failure)return 'interrupted';
 return ['stop','length','tool_calls'].includes(finish)?finish:'stop';
}
