// Only Hub-owned history, never unrelated WorkBuddy transcripts.
export function uniqueHubChats(input){
 const seen=new Set();return (Array.isArray(input)?input:[]).filter(c=>{
  if(!c||typeof c.id!=="string"||!c.id||seen.has(c.id))return false;seen.add(c.id);return true
 })
}
export function workspaceGroup(c,explicit=[]){
 const userGroup=typeof c.group==="string"?c.group:"";
 const isCli=!!c.wb_session||[c?.engine?.provider,c?.agent?.provider,c?.provider].some(p=>p==="workbuddy"||p==="codebuddy");
 // A real named user folder is kept, including a deliberately created one named WorkBuddy.
 if(userGroup&&(!isCli||!/^workbuddy$/i.test(userGroup)||explicit.includes(userGroup)))return userGroup;
 return isCli?"":c.folder_names?.[0]?.name||""
}
