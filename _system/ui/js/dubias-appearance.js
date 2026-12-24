// Presentation only. Match the returned model identifier, never infer a model from its score.
// Icons: @lobehub/icons-static-svg 1.107.0; see /ui/assets/dubias-lobe/LICENSE.txt.
const families=[
 [/^claude(?:[-._ ]|$)/,"claude","Claude"],
 [/^(?:gpt(?:[-._ ]|\d|$)|o[134](?:[-._ ]|$)|chatgpt(?:[-._ ]|$))/,"openai","OpenAI",1],
 [/^gemini(?:[-._ ]|$)/,"gemini","Gemini"],
 [/^grok(?:[-._ ]|$)/,"grok","Grok",1],
 [/^glm(?:[-._ ]|\d|$)/,"zai","Z.ai",1],
 [/^qwen(?:[-._ ]|\d|$)/,"qwen","Qwen"],
 [/^kimi(?:[-._ ]|$)/,"kimi","Kimi"],
 [/^(?:hy[34]|hunyuan)(?:[-._ ]|$)/,"hunyuan","Tencent Hunyuan"],
 [/^muse[-._ ](?:spark|wonder|ember)(?:[-._ ]|$)/,"meta","Meta"],
 [/^mimo(?:[-._ ]|$)/,"xiaomimimo","Xiaomi MiMo",1],
 [/^step(?:[-._ ]|\d|$)/,"stepfun","StepFun"],
 [/^deepseek(?:[-._ ]|$)/,"deepseek","DeepSeek"],
 [/^seed(?:[-._ ]|\d|$)/,"bytedance","ByteDance"],
 [/^minimax(?:[-._ ]|$)/,"minimax","MiniMax"],
 [/^swe-2\.1$/,"","Cognition"],
 [/^ergo-1\.0$/,"aws","AWS"],
];
export function duBrand(id,label) {
 // An unfamiliar non-empty id stays neutral even if its display label mentions a known model.
 const candidate=typeof id==="string"&&id.trim()?id:typeof label==="string"?label:"";
 const clean=candidate.trim().toLowerCase();
 if(!clean||clean.includes("/")||clean.includes("\\")||clean.length>128)return null;
 const row=families.find(([pattern])=>pattern.test(clean));
 return row?{icon:row[1],name:row[2],mono:!!row[3]}:null;
}
export function duScore(value,used,locale) {
 if(used!==3||typeof value!=="number"||!Number.isFinite(value)||value<0||value>1)return null;
 const fmt=n=>new Intl.NumberFormat(locale,{style:"percent",maximumFractionDigits:1}).format(n);
 const text=value>0&&value<.001?"<"+fmt(.001):value>.999&&value<1?">"+fmt(.999):fmt(value);
 return {text,width:value*100};
}
// Home's actual hubDock keyframe, triggered at most once when the card first enters the
// user's viewport, even below the provider grid. This does not hide/focus/remount form inputs.
export function observeDuEntry(el){
 if(!el)return;
 const mq=window.matchMedia("(prefers-reduced-motion: reduce), (forced-colors: active)");
 if(mq.matches||document.hidden||document.documentElement.classList.contains("hub-still")||!window.IntersectionObserver)return;
 let io=null,frame=0,done=false;
 const detach=()=>{io?.disconnect();cancelAnimationFrame(frame);el.classList.remove("du-arriving");};
 const settle=()=>{if(done)return;done=true;detach();mq.removeEventListener("change",settle);
  el.removeEventListener("animationend",ended);el.removeEventListener("pointerdown",settle,true);
  el.removeEventListener("keydown",settle,true);document.removeEventListener("visibilitychange",visibility);};
 const ended=e=>{if(e.target===el&&e.animationName==="hubDock")settle()};
 const visibility=()=>{if(document.hidden)settle()};
 mq.addEventListener("change",settle);el.addEventListener("animationend",ended);
 el.addEventListener("pointerdown",settle,true);el.addEventListener("keydown",settle,true);
 document.addEventListener("visibilitychange",visibility);
 io=new IntersectionObserver(entries=>{if(done||!entries.some(x=>x.isIntersecting&&x.intersectionRect.height>1))return;
   io.disconnect();frame=requestAnimationFrame(()=>{if(done||!el.isConnected||mq.matches||document.hidden)return settle();
     el.classList.add("du-arriving");el.dispatchEvent(new Event("hub-entry-sweep"));
   });
 },{threshold:[0,.01,.1],rootMargin:"0px 0px -1px"});
 io.observe(el);return settle;
}
