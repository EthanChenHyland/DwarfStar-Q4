// Repetition guard for one streamed model response (M7). Pure and model-free: it sees text deltas, keeps scalars
// and a rolling window of word shingles in memory, and never stores, logs or returns the text itself.
//
// Signal: the share of distinct 12-word shingles in the last 2,000 words of one channel. Ordinary prose, code and
// reasoning stay near 1.0; M6's runaway LOW turn sat at 0.16 for 35,000 words. A channel trips only after it has
// produced min_words, its window is full, and the ratio has stayed at or below the threshold for sustain_checks
// consecutive checks, so a repeated block, table or log excerpt of normal size never trips it.
//
// Reasoning and visible text are separate channels with separate thresholds (visible text is stricter, since
// repeated output there can be legitimate). Tool-call arguments are never inspected, and once a tool call starts
// the guard is disarmed for the rest of the response, so it can never cut a tool call's JSON in half.
export const GUARD_DEFAULTS={
 enabled:true,shingle_words:12,window_words:2000,check_every_words:250,
 reasoning:{min_words:3000,max_distinct_ratio:0.35,sustain_checks:4},
 content:{min_words:3000,max_distinct_ratio:0.2,sustain_checks:6},
};
export type GuardChannel='reasoning'|'content';
export type GuardTrip={channel:GuardChannel,words:number,distinct_ratio:number,window_words:number,shingle_words:number,threshold:number,sustain_checks:number};
class Channel {
 words=0;since=0;streak=0;ratio=1;tail='';recent:string[]=[];queue:string[]=[];head=0;counts=new Map<string,number>();
 constructor(public n:number,public window:number){}
 word(w:string){
  this.words++;this.since++;this.recent.push(w);if(this.recent.length>this.n)this.recent.shift();
  if(this.recent.length<this.n)return;
  const key=this.recent.join('\u0001');this.queue.push(key);this.counts.set(key,(this.counts.get(key)??0)+1);
  if(this.queue.length-this.head>this.window){const old=this.queue[this.head++],c=this.counts.get(old)!-1;if(c)this.counts.set(old,c);else this.counts.delete(old);}
  if(this.head>4096){this.queue=this.queue.slice(this.head);this.head=0;}
 }
 // A chunk may end inside a word: hold the unfinished word until whitespace closes it.
 feed(text:string){const parts=(this.tail+text).split(/\s+/);this.tail=parts.pop()??'';for(const w of parts)if(w)this.word(w);}
 full(){return this.queue.length-this.head>=this.window;}
 distinct(){const size=this.queue.length-this.head;return size?this.counts.size/size:1;}
}
export class RepetitionGuard {
 settings:any;channels:Record<GuardChannel,Channel>;armed:boolean;tripped:GuardTrip|null=null;peak:{reasoning:number,content:number}={reasoning:1,content:1};
 constructor(settings:any={}){
  const s={...GUARD_DEFAULTS,...settings,reasoning:{...GUARD_DEFAULTS.reasoning,...settings.reasoning},content:{...GUARD_DEFAULTS.content,...settings.content}};
  this.settings=s;this.armed=s.enabled!==false;
  this.channels={reasoning:new Channel(s.shingle_words,s.window_words),content:new Channel(s.shingle_words,s.window_words)};
 }
 /** A tool call has begun: from here on nothing may stop the response. */
 disarm(){this.armed=false;}
 /** Feed one text delta; returns the trip the first time the guard fires, else null. */
 feed(channel:GuardChannel,text:string):GuardTrip|null{
  if(!this.armed||this.tripped||!text)return null;
  // Text-form tool calls (a template's own markup) count as a tool call starting.
  if(channel==='content'&&/<tool_call>|<function=/.test(text)){this.disarm();return null;}
  const c=this.channels[channel],limits=this.settings[channel];c.feed(text);
  if(c.since<this.settings.check_every_words||c.words<limits.min_words||!c.full())return null;
  c.since=0;c.ratio=c.distinct();this.peak[channel]=Math.min(this.peak[channel],c.ratio);
  c.streak=c.ratio<=limits.max_distinct_ratio?c.streak+1:0;
  if(c.streak<limits.sustain_checks)return null;
  this.armed=false;
  this.tripped={channel,words:c.words,distinct_ratio:Math.round(c.ratio*1000)/1000,window_words:this.settings.window_words,shingle_words:this.settings.shingle_words,threshold:limits.max_distinct_ratio,sustain_checks:limits.sustain_checks};
  return this.tripped;
 }
 /** Scalars only, for receipts and tests. */
 summary(){return {armed:this.armed,tripped:this.tripped,reasoning_words:this.channels.reasoning.words,content_words:this.channels.content.words,min_distinct_ratio:{reasoning:Math.round(this.peak.reasoning*1000)/1000,content:Math.round(this.peak.content*1000)/1000}};}
}
export const GUARD_STOPPED=(t:GuardTrip)=>`DwarfStar Q4 stopped this model response: its ${t.channel==='reasoning'?'reasoning':'reply'} was repeating itself (repetition guard, after ${t.words.toLocaleString('en-US')} words; ${Math.round(t.distinct_ratio*100)}% of recent phrasing was new). Nothing from this response was run.`;
export const GUARD_CONTINUE='Your previous response was stopped because its reasoning started repeating the same text. Do not restart or repeat the analysis. Take the next concrete step now: one tool call, or the final answer if the task is done.';
