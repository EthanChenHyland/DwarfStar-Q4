// M7: replay recorded agent sessions (validation ACP event logs, .jsonl or .jsonl.gz) through the repetition guard.
//   bun scripts/validate/guard/replay.ts EVENTS... > result.json
// A segment is the reasoning and reply text between two tool calls (one model request in these logs). Prints scalars
// only: segment counts, words, the lowest distinct-shingle ratio seen, and any trip with its position. Never text.
// Each segment's reasoning also goes through Oh My Pi's own ThinkingLoopDetector (Q4's copy): exact cycles only (what
// it applies to Qwen) and with its semantic heuristics (what it applies to Gemini, DeepSeek and Grok), for comparison.
import {readFileSync} from 'node:fs';
import {RepetitionGuard,GUARD_DEFAULTS} from '../../../acp/repetition-guard.ts';
import {ThinkingLoopDetector} from '../../../acp/vendor/omp/pi-ai/src/utils/thinking-loop.ts';
const rows:any[]=[];
for(const file of process.argv.slice(2)){
 const raw=readFileSync(file),text=file.endsWith('.gz')?new TextDecoder().decode(Bun.gunzipSync(raw)):raw.toString();
 let guard=new RepetitionGuard(GUARD_DEFAULTS),start:number|null=null,segments=0,trips:any[]=[],maxWords=0,minRatio=1;
 const omp:any={exact:[],semantic:[]},ratios:number[]=[];let exact=new ThinkingLoopDetector(false),semantic=new ThinkingLoopDetector(true),hit={exact:false,semantic:false},words=0;
 const close=()=>{const s=guard.summary();if(s.reasoning_words+s.content_words){segments++;ratios.push(Math.round(Math.min(s.min_distinct_ratio.reasoning,s.min_distinct_ratio.content)*1000)/1000);maxWords=Math.max(maxWords,s.reasoning_words+s.content_words);minRatio=Math.min(minRatio,s.min_distinct_ratio.reasoning,s.min_distinct_ratio.content);}guard=new RepetitionGuard(GUARD_DEFAULTS);start=null;exact=new ThinkingLoopDetector(false);semantic=new ThinkingLoopDetector(true);hit={exact:false,semantic:false};words=0;};
 for(const line of text.split('\n')){
  if(!line)continue;const e=JSON.parse(line),m=e.received;if(!m||typeof m!=='object')continue;
  if(m.result?.stopReason){close();continue;}
  const u=m.params?.update;if(!u)continue;const t=Number(e.t);
  if(u.sessionUpdate==='tool_call'){close();continue;}
  const channel=u.sessionUpdate==='agent_thought_chunk'?'reasoning':u.sessionUpdate==='agent_message_chunk'?'content':null;
  if(!channel||typeof u.content?.text!=='string')continue;
  start??=t;const trip=guard.feed(channel,u.content.text);
  if(channel==='reasoning'){words+=u.content.text.split(/\s+/).filter(Boolean).length;
   for(const [k,d] of [['exact',exact],['semantic',semantic]] as const)if(!hit[k]){const r=d.push(u.content.text);if(r){hit[k]=true;omp[k].push({segment:segments+1,reasoning_words:words,seconds_into_segment:Math.round((t-start)*10)/10,reason:r.replace(/[^\w ,×().-]/g,'').slice(0,90)});}}}
  if(trip)trips.push({...trip,segment:segments+1,seconds_into_segment:Math.round((t-start)*10)/10});
 }
 close();rows.push({file:file.split('/').slice(-3).join('/'),segments,max_segment_words:maxWords,min_distinct_ratio:Math.round(minRatio*1000)/1000,trips,omp_exact:omp.exact,omp_semantic:omp.semantic,segment_min_ratios:ratios});
}
console.log(JSON.stringify(rows,null,1));
