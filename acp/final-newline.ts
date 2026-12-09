// M12: a whole-file `write` keeps the line breaks that end an existing text file.
// Oh My Pi's read view numbers lines and lets a trailing newline close the last line, so "a\nb\n" and "a\nb" look
// the same to the model, and a full rewrite of an existing file usually dropped the ending (all 9 M11 rewrites; the
// M11 fixtures end in a blank line, "\n\n"). The agent's extension (agent-tools/extension.ts) revises the write's
// content through Oh My Pi's documented tool_call input revision, before the tool runs. Nothing else changes:
//   - only an existing regular text file (no NUL in its first 8 KiB) that ends in one or more line breaks;
//   - only when the new content is non-empty and ends without any line break: the original's own trailing run
//     ("\n", or "\n\n" for a final blank line, ...) is put back, never more or fewer;
//   - content that ends in a line break is the model's choice and is kept as written;
//   - a file with no final newline stays without; new files, empty content, binary files and replace edits are
//     untouched; no line-ending normalization (the added breaks follow the content's own style).
import {closeSync,fstatSync,openSync,readSync} from 'node:fs';
import {homedir} from 'node:os';
import {isAbsolute,resolve} from 'node:path';

const SNIFF=8192;
const TAIL=4096;

/** The existing file's head (for the binary check) and up to its last 4 KiB; undefined if it is not a regular file. */
export function fileEnds(path:string):{head:Uint8Array,tail:Uint8Array}|undefined{
 let fd:number|undefined;
 try{
  fd=openSync(path,'r');const stat=fstatSync(fd);if(!stat.isFile())return undefined;
  const head=new Uint8Array(Math.min(stat.size,SNIFF));readSync(fd,head,0,head.length,0);
  const tail=new Uint8Array(Math.min(stat.size,TAIL));readSync(fd,tail,0,tail.length,stat.size-tail.length);
  return {head,tail};
 }catch{return undefined;}finally{if(fd!==undefined)closeSync(fd);}
}

/** The run of line breaks that ends a text file: how many, and whether they are CRLF; undefined if none or binary. */
export function finalBreaks(head:Uint8Array,tail:Uint8Array):{count:number,crlf:boolean}|undefined{
 if(head.includes(0))return undefined;
 let at=tail.length,count=0,crlf=false;
 while(at>0&&tail[at-1]===10){count++;at--;if(at>0&&tail[at-1]===13){crlf=true;at--;}}
 return count?{count,crlf}:undefined;
}

/** The content to write: `content` plus the original's trailing line breaks when the rules above call for them. */
export function preserveFinalNewline(content:string,ends:{head:Uint8Array,tail:Uint8Array}|undefined):string{
 if(!ends||content.length===0||content.endsWith('\n')||content.endsWith('\r'))return content;
 const original=finalBreaks(ends.head,ends.tail);
 if(!original)return content;
 // Follow the line endings the new content uses; a single-line content takes the original's.
 const ending=content.includes('\r\n')?'\r\n':content.includes('\n')?'\n':original.crlf?'\r\n':'\n';
 return content+ending.repeat(original.count);
}

/** The local file a write's `path` names, or undefined for URL-style targets (local://, xd://, ...). */
export function writeTarget(path:unknown,cwd:string):string|undefined{
 if(typeof path!=='string'||path.length===0||path.includes('://'))return undefined;
 const expanded=path==='~'?homedir():path.startsWith('~/')?homedir()+path.slice(1):path;
 return isAbsolute(expanded)?expanded:resolve(cwd,expanded);
}

/** tool_call revision for `write`: the revised input, or undefined to leave the call as it is. */
export function reviseWrite(input:any,cwd:string):any|undefined{
 if(!input||typeof input.content!=='string')return undefined;
 const target=writeTarget(input.path,cwd);if(!target)return undefined;
 const content=preserveFinalNewline(input.content,fileEnds(target));
 return content===input.content?undefined:{...input,content};
}
