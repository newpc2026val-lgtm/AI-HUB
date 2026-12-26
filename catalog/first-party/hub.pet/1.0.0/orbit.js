/*
MIT License

Copyright (c) 2026 AI Sync Hub project (newpc2026val-lgtm)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

Scope of this licence

MIT applies only to the AI Sync Hub project's copyright-controlled original
Orbit implementation and documentation. Embedded visual paths and any
third-party material are excluded from the grant unless copyright ownership
is established; the provenance of the embedded visual paths is not
independently certified. No rights to another creator's artwork, trademarks,
or dependencies are granted. See PROVENANCE-LICENSE.md in the repository
for the provenance limitation. Hub runtime primitives have their own notices.
The MIT text and this scope are retained inside the downloaded JS and CSS
so that redistribution of the code preserves the required notices.
*/
// Orbit • local, silent companion. This component never requests media,
// watches other windows or reads the contents of drafts and chats.
import { html, useState, useEffect, useRef, useLayoutEffect, Icon, prefs, cx } from "/ui/js/lib.js";
import {getLang} from "/ui/js/i18n.js";
import {playGuide} from "/ui/js/guide.js";
const L=(uk,en)=>getLang()==="en"?en:uk;
const STORE="orbit:portraits:1";
const labels=[
 ["Форма","Shape", ["Хмарка","Коло","Трикутник","Пігулка","Жабка","Серце","Метелик","Брунька","Пелюстки","Камінчик","Ромб"],
   ["Cloud","Circle","Triangle","Pill","Frog","Heart","Butterfly","Bud","Petals","Pebble","Diamond"]],
 ["Очі","Eyes", ["Овали","Намистинки","Зірочки","Сяйво","Крапки","Усмішка","Погляд","Сонні"],
   ["Ovals","Beads","Stars","Shine","Dots","Smile","Curious","Sleepy"]],
 ["Окуляри","Glasses", ["Без окулярів","Монокль","Круглі","Сонцезахисні","Котячі","Темні круглі"],
   ["No glasses","Monocle","Round","Sunglasses","Cat eye","Dark round"]],
 ["Аксесуари","Accessories", ["Без прикрас","Навушники","Метелик","Берет","Казанок","Кепка","Помпон","Бантик","Корона"],
   ["No accessory","Headphones","Bow tie","Beret","Bowler","Cap","Pompom","Bow","Crown"]],
 ["Текстури","Textures", ["Перламутр","Оксамит","Скло"],["Pearl","Velvet","Glass"]]
];
const palette=[
 ["#edf0ff","#bcc8e7","Перлина","Pearl"],["#ff80b4","#cf2b72","Рожевий","Pink"],["#e974e2","#9a299c","Орхідея","Orchid"],
 ["#a974ff","#6435c8","Лаванда","Lavender"],["#569aff","#1244c6","Океан","Ocean"],["#36d3ff","#0473ce","Небо","Sky"],
 ["#2edfc0","#018677","М’ята","Mint"],["#d0ee3f","#6b9c13","Лайм","Lime"],["#ffdd56","#e69811","Мед","Honey"],["#ff9066","#d74220","Корал","Coral"]
];
const gear=[
 ["#24283a","#0d111b","Онікс","Onyx"],["#f3f3f1","#939ba7","Перлина","Pearl"],
 ["#68778e","#303b54","Графіт","Slate"],["#6551bf","#302780","Ірис","Iris"],
 ["#ca873e","#77402a","Мідь","Copper"],["#488f88","#184b47","Морський","Marine"],
 ["#ca5473","#793047","Рожевий","Rose"],["#336cc8","#1b3369","Ультрамарин","Ultramarine"]
];
const WARDROBE=[[0,0,0,0,0,0],[2,7,2,2,2,8],[5,0,5,0,0,2],[8,1,1,0,1,9],[4,3,0,2,0,7],[1,7,0,1,1,1],[9,0,0,3,1,4],[10,5,3,6,0,8]];
const maxima=[...labels.map(row=>row[2].length),palette.length,gear.length,gear.length];
const defaults=WARDROBE.map(look=>[...look,0,0]);
const HATCH="orbit:hatched:2";
export const hatchNames=["Valentino","Devin","Milo","Pip","Cleo","Remy","Luna","Scout","Ivy","Otto","Nico","Jules","Faye","Robin"];
export function newLook(random=Math.random){
 const roll=n=>Math.floor(Math.min(.99999,Math.max(0,random()))*n);
 const shape=roll(maxima[0]),hat=roll(maxima[3]),g=roll(maxima[2]);
 return {name:hatchNames[roll(hatchNames.length)],
  look:[shape,roll(maxima[1]),g,hat,roll(maxima[4]),roll(maxima[5]),roll(gear.length),roll(gear.length)]};
}
function normalize(value){
 const outfits=(Array.isArray(value?.outfits)?value.outfits:[]).slice(0,12)
 .filter(a=>Array.isArray(a)&&[6,8].includes(a.length)&&a.every((v,i)=>Number.isInteger(v)&&v>=0&&v<maxima[i]))
 .map(a=>a.length===6?[...a,0,0]:a);
 const name=typeof value?.name==="string"?Array.from(value.name.replace(/[\u0000-\u001f\u007f\u202A-\u202E\u2066-\u2069]/g,"").trim()).slice(0,18).join(""):"";
 return {outfits:outfits.length?outfits:defaults,index:Number.isInteger(value?.index)&&outfits[value.index]?value.index:0,name:name||"Dot",still:value?.still===true};
}

const read=()=>normalize(prefs.get(STORE,null));
function save(v){prefs.set(STORE,normalize(v)); window.dispatchEvent(new Event("orbit-changed"))}
function usePortrait(){
  const [v,set]=useState(read);
  useEffect(()=>{
    const sync=()=>set(read()); window.addEventListener("orbit-changed",sync);
    return ()=>window.removeEventListener("orbit-changed",sync);
  },[]);return v;
}
const request=mode=>window.dispatchEvent(new CustomEvent("orbit-open",{detail:mode}));
const isStill=()=>document.documentElement.classList.contains("hub-still")||matchMedia("(prefers-reduced-motion: reduce)").matches;
const shapes=[
 "M36 18C42 8 54 8 61 16C73 12 85 20 85 34C96 42 97 57 86 65C85 78 78 84 66 84C59 95 44 96 35 85C21 87 12 77 14 64C3 55 5 40 16 33C17 22 26 16 36 18Z",
 "M50 10a41 41 0 1 0 0 82a41 41 0 1 0 0-82Z",
 "M35 21Q50 0 65 21L90 66Q98 88 74 89H26Q2 88 10 66Z",
 "M34 21H66a30 30 0 1 1 0 60H34a30 30 0 1 1 0-60Z",
 "M12 43C10 21 24 9 37 17Q42 20 43 24Q50 22 57 24C68 4 92 18 88 43C108 70 82 89 58 88H42C15 88-5 70 12 43Z",
 "M50 88C31 88 2 47 8 28C14 6 38 5 50 26C64 5 87 7 92 29C96 52 66 88 50 88Z",
 "M50 25C12-7-2 34 19 51C0 72 24 99 50 78C78 98 100 72 81 51C99 29 82-3 50 25Z",
 "M43 22C33 4 51 1 55 14C66-1 76 14 59 24C100 34 94 91 50 92C6 91-1 35 43 22Z",
 "M42 14C47 5 59 6 63 14Q81 11 83 26Q96 29 90 44Q103 54 91 64Q92 79 78 79Q73 95 58 88Q45 100 35 88Q18 93 16 76Q1 74 10 57Q-1 44 13 36Q11 21 28 22Q31 11 42 14Z",
 "M27 15L60 10Q73 10 78 21L91 49Q95 59 89 68L72 86Q63 94 52 90L19 79Q7 75 8 61L12 32Q14 20 27 15Z",
 "M37 14Q50 1 63 14L90 42Q100 52 90 63L63 89Q50 101 37 89L10 63Q0 52 10 42Z"
];
let next=0;
function Eyes({kind,side}){
 const d=side>0;
 if(kind===5||kind===7)return html`<path d=${kind===5?"M-4 1Q0 -5 4 1":"M-4 0Q0 5 4 0"} stroke="#171722" stroke-linecap="round" stroke-width="2.6" fill="none"/>`;
 const radius=[4,3.2,6.1,5,2.1,4,d?5.1:4][kind]||4;
 return html`<g>
  <ellipse rx=${radius} ry=${kind===2?7.5:kind===3?6.6:kind===0?6.15:radius+.75} fill="#15151b"/>
  ${kind===2?html`<path d="M0 -5Q.5 -1 4 0Q.5 1 0 5Q-.5 1 -4 0Q-.5 -1 0 -5" fill="white"/>`:
    html`<circle cx="-1" cy=${-Math.min(radius*.65,2.7)} r=${kind===3?2.5:kind===4?.5:1} opacity=${kind===0?.45:.9} fill="#fff" />`}
  ${kind===3&&html`<circle cx="1.75" cy="2.2" r="1.25" fill="white" opacity=".9" />`}
 </g>`
}
const eyeSpace=shape=>shape===4?15.4:shape===2?9.2:10.8;
const headAnchors=[
 [50,13,1,0,1,1,80],[50,10,.95,0,.94,1.04,80],[50,11,.86,0,.83,1.02,81],
 [50,20,.98,0,1.02,.76,72],[47,20,.79,-6,1.05,.91,78],[50,19,1.05,-4,1.02,1,71],
 [50,18,.91,0,1.02,.85,78],[50,19,.86,-8,.96,1,82],[52,13,.92,4,1.01,.98,79],
 [48,11,.91,-9,.96,.98,77],[50,12,.87,0,.94,.96,79]
];
function Glasses({kind,y,space,tone,lit}){
 if(!kind)return null;
 const open=kind===1||kind===2, round=kind===2||kind===5;
 const [color,dark]=gear[tone]||gear[0],label=open?"clear":"opaque";
 return html`<g class=${"orbit-frames "+label} transform=${"translate(50 "+y+") scale("+(space/10.8)+" 1)"} stroke=${color} stroke-width="2.25" stroke-linejoin="round" stroke-linecap="round" fill="none">
   ${kind===1?html`<g><circle cx="10.7" r="10.65" fill="#fff" fill-opacity=".12"/>
      <circle cx="10.7" r="9.25" stroke="#fff" stroke-width=".7" stroke-opacity=".6"/>
      <path d="M17 8Q19 17 24 19Q28 22 30 20" stroke=${dark} stroke-width="1.35"/></g>`:html`<g>
   <path d="M-4 -1.8Q0 -4.3 4 -1.8" stroke-width="2.5"/>
   ${[-1,1].map(s=>html`<g transform=${"scale("+s+" 1)"}>
     ${round?html`<ellipse cx="12.15" rx="9.3" ry=${kind===2?11.1:9} fill=${open?"#fff":dark} fill-opacity=${open?.16:1}/>`:
       html`<path fill=${dark} d=${kind===4?"M3.5 -4Q12 -8 24.9 -8.9L22.2 4.5Q11 13 6.2 6.6Z":"M3 -6Q12 -8.3 24 -6.2L22 4.1Q21 8 12 8.7Q6 8.8 4.8 4.4Z"}/>`}
     <path class="orbit-lens-flash" d=${round?"M7.2 -3.9Q9.4 -7.2 12.5 -7":"M7.2 -3.6Q11.9 -5.2 16.5 -5"} stroke="#fff" stroke-width=${lit?2.2:1.25} opacity=${lit?".92":".43"}/>
     ${!open&&lit&&html`<path d="M15 -1 18 -3M17 2 20 0" stroke="#fff" stroke-width=".9" opacity=".5"/>`}
   </g>`)}
   </g>`}
 </g>`
}
function Accessory({kind,shape,tone}){
 if(!kind)return null;
 const [color,dark]=gear[tone]||gear[0], [x,y,scale,angle,hx,hy,bottom]=headAnchors[shape];
 const item=[
  "",html`<g>
   <path d="M11 52V46C11 2 89 2 89 46V52" fill="none" stroke=${color} stroke-width="5.1"/>
   <path d="M18 39C20 3 80 3 82 39" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="1.1"/>
   ${[-1,1].map(n=>html`<g transform=${"translate("+(50+39*n)+" 52) rotate("+(-n*8)+")"}><rect x="-6.2" y="-11" width="12.4" height="23.5" rx="5.5" fill=${dark}/>
     <rect x="-5.45" y="-8.2" width="9" height="17.1" rx="4" fill=${color}/><path d="M-3.8 -5V4" stroke="#fff" stroke-opacity=".35" stroke-linecap="round"/></g>`)}
  </g>`,html`<g transform="translate(50 79)"><path d="M0 -2L-14 -8Q-19 -10 -18 0Q-19 10 -13 8L0 3L13 8Q19 10 18 0Q19 -10 14 -8Z" stroke=${dark} stroke-width=".55"/>
      <rect x="-3.8" y="-4.6" width="7.6" height="9.2" rx="2.6" fill=${dark}/></g>`,
  html`<g transform="rotate(-10 50 18)"><path d="M25 21C22 11 38 5 48 5Q49 1 51 2Q54 2 54 6Q75 8 75 17Q73 26 25 21"/>
     <path d="M27 19Q53 23 74 17M33 12Q40 8 49 8" stroke=${dark} stroke-width="1.05" fill="none"/></g>`,
  html`<g><path d="M32 20Q32 2 50 2Q68 2 68 20Z"/><path d="M33 15.5H67V21H33Z" fill=${dark}/><ellipse cx="50" cy="21" rx="24" ry="3.25"/>
     <path d="M40 9Q43 6 49 6" stroke="#fff" stroke-opacity=".41" stroke-width="1.15" fill="none"/></g>`,
  html`<g transform="rotate(9 50 16)"><path d="M26 22Q29 3 50 3Q73 4 74 22Z"/><ellipse cx="61" cy="23" rx="23" ry="3.7" fill=${dark}/>
     <path d="M48 5Q57 9 59 20" stroke="#fff" stroke-opacity=".26" stroke-width="1.2" fill="none"/></g>`,
  html`<g><circle cx="50" cy="8" r="7.1"/><circle cx="48" cy="6" r="2.15" fill="#fff" opacity=".34"/><rect x="35.5" y="14" width="29" height="8.5" rx="3.8" fill=${dark}/></g>`,
  html`<g transform="translate(57 16) rotate(12)"><path d="M0 -2C-21-25-21 17 0 4C20 17 21-25 0-2"/><circle r="4.4" fill=${dark}/><path d="M5 0 15 -6M-5 0l-10-6" stroke="#fff" stroke-opacity=".26" stroke-width="1.15"/></g>`,
  html`<g><path d="M34 21L30 6L41 14L50 3L59 14L70 6L66 21Z"/><rect x="35" y="19" width="30" height="4.15" rx="1.9" fill=${dark}/>
    <path d="m50 10 2.4 4.9-2.4 4-2.4-4Z" fill="#ffdf7b"/></g>`
 ];
 const tf=kind===1?"translate(50 50) scale("+hx+" "+hy+") translate(-50 -50)":
  kind===2?"translate(50 "+bottom+") scale(.88) translate(-50 -79)":
  "translate("+x+" "+y+") rotate("+angle+") scale("+scale+") translate(-50 -18)";
 return html`<g class="orbit-gear" fill=${color} transform=${tf}>${item[kind]}</g>`
}
function Portrait({look,animate=false,mood="",mini=false}){
 const [shape,eyes,glasses,hat,texture,col,hatTone=0,glassTone=0]=look,[fill,shadow]=palette[col];
 const margin=shape===2?6:shape===4?-6:shape===5?-3:0,space=eyeSpace(shape),opaque=glasses>=3;
 const [id]=useState(()=>"orbit-"+(++next)+"-");
 const pearl=texture===0,velvet=texture===1;
 const uid=k=>"url(#"+id+k+")";
 const path=shapes[shape];
 const mode=mood==="joy"?5:mood==="play"?2:mood==="sleep"?7:mood==="focus"?6:eyes;
 return html`<svg class=${cx("orbit-face",animate&&"is-alive",mini&&"sample")} aria-hidden="true" width="100" height="100" viewBox="0 0 100 100">
  <defs>
    <radialGradient id=${id+"body"} cx=".44" cy=".36" r=".66">
      <stop stop-color=${col?fill:"#f8f9ff"} /><stop offset=".58" stop-color=${fill} />
      <stop offset=".87" stop-color=${shadow} /><stop offset="1" stop-color=${fill}/>
    </radialGradient>
    <linearGradient id=${id+"edge"} x2=".18" y2="1">
      <stop stop-color="white" stop-opacity=".52"/><stop offset=".59" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color=${shadow} stop-opacity=".47"/>
    </linearGradient>
    <radialGradient id=${id+"shine"}><stop stop-color="white" stop-opacity=${col?".74":"1"}/><stop offset=".9" stop-color="white" stop-opacity="0"/></radialGradient>
    <clipPath id=${id+"clip"}><path d=${path}/></clipPath>
    ${velvet&&html`<pattern id=${id+"velvet"} width="5" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(26)">
      <circle r=".7" cx="1" cy="2" fill="#313044" opacity=".12"/><circle r=".77" cx="3" cy="3" fill="#fff" opacity=".3"/>
      <path d="M0 1L2 0M4 6L5 5M1 4L0 6" stroke="#333744" opacity=".1" stroke-width=".55"/>
    </pattern>`}
  </defs>
  <g class="orbit-body">
    <path d=${path} fill=${uid("body")} stroke=${shadow} stroke-width=".85" stroke-opacity=".5" />
    <g clip-path=${uid("clip")}>
      <path d=${path} fill=${uid("edge")} stroke=${shadow} stroke-opacity=".18" stroke-width="4.5"/>
      ${velvet?html`<path d=${path} fill=${uid("velvet")}/>`:
      html`<g><ellipse cx=${shape===2?"44":"32"} cy=${shape===3?"32":"26"} rx="16" ry="8.5" transform="rotate(-34 32 26)" fill=${uid("shine")}/>
        <ellipse cx="66" cy="76" rx="20" ry="8" fill=${uid("shine")} opacity=".25" transform="rotate(-32 66 76)"/>
        ${!pearl&&html`<path d=${path} stroke="white" stroke-width="7" opacity=".4" fill="none"/><path d="M10 25C20 66 52 24 97 48V-5H0Z" fill="#fff" opacity=".31"/>`}</g>`}
    </g>
    ${!opaque&&html`<g transform=${"translate(50 "+(50+margin)+")"}>
      <g class="orbit-look"><g class="orbit-blink">
        ${[-1,1].map(n=>html`<g transform=${"translate("+n*space+" 0)"}><${Eyes} kind=${mode} side=${n} /></g>`)}
      </g></g>
    </g>`}
    <${Glasses} kind=${glasses} y=${50+margin} space=${space} tone=${glassTone} lit=${mood==="joy"||mood==="play"||mood==="focus"}/>
    <${Accessory} kind=${hat} shape=${shape} tone=${hatTone}/>
  </g>
 </svg>`;
}

function useDiscover(){
 const [hatched,show]=useState(()=>prefs.get(HATCH,false)===true);
 const [egg,setEgg]=useState(null), tap=useRef(null), born=useRef(null);
 useEffect(()=>{
   if(hatched)return;
   let idle=0,emerge=0;
   const onTap=e=>{
     const d=e.detail;
     if(!d?.home||![d.x,d.y].every(Number.isFinite)||d.x<1||d.x>innerWidth||d.y<1||d.y>innerHeight||
        document.querySelector(".hub-guide,dialog[open]")||tap.current?.n>=9)return;
     const t=performance.now(),old=tap.current;
     const seen=old&&t-old.t<6600&&Math.hypot(d.x-old.x,d.y-old.y)<(old.n<4?235:135);
     const s=seen?{...old,n:old.n+1,t}:{x:d.x,y:d.y,n:1,t};
     tap.current=s;
     clearTimeout(idle);
     if(s.n>=3)setEgg(s);
     else setEgg(null);
     if(s.n<9){
       idle=setTimeout(()=>{tap.current=null;setEgg(null)},6600);
       return;
     }
     emerge=setTimeout(()=>{
       if(!document.querySelector(".home-page")||document.querySelector(".hub-guide"))return;
       const prior=prefs.get(STORE,null),draw=newLook();
       if(!prior){
         save({name:draw.name,outfits:[draw.look,...defaults],index:0,still:false});
       } else {
         // Leave a customized outfit and name intact when migrating old saves.
         const was=normalize(prior);
         if(was.outfits.length<12) save({...was,outfits:[...was.outfits,draw.look]});
       }
       born.current=s;
       prefs.set(HATCH,true);
       setEgg(null);show(true);
     },isStill()?24:510);
   };
   addEventListener("hub-background-tap",onTap);
   return ()=>{removeEventListener("hub-background-tap",onTap);clearTimeout(idle);clearTimeout(emerge)};
 },[hatched]);
 return {hatched,egg,born};
}
function Egg({s}){
 if(!s)return null;
 const phase=s.n>=9?"burst":s.n>=7?"crack":s.n>=5?"rise":"pulse";
 return html`<div class="onboard-egg" data-egg=${phase} data-count=${s.n} aria-hidden="true" style=${{left:s.x+"px",top:s.y+"px"}}>
  <span class="egg-halo"></span>
  <span class="egg-dome"><svg width="62" height="62" viewBox="0 0 62 62"><path d="M31 2 24 17 32 23 27 34 39 38 33 47 37 58" fill="none" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
  ${Array.from({length:10},(_,i)=>html`<b class="egg-part" style=${{"--angle":i*36+"deg","--length":(40+i%3*12)+"px","--j":i}}></b>`)}
 </div>`;
}

export function Companion(){
 const pet=usePortrait(),node=useRef(null),[mood,setMood]=useState(""),[tap,reactTap]=useState(0),{hatched,egg,born}=useDiscover();
 const lastTap=useRef(0);
 const awake=useRef(null), last=useRef(0), timer=useRef(0);
 const greet=()=>{
   if(!hatched)return;
   // Even with motion off, a greeting changes expression briefly without movement.
   awake.current?.();
   const now=performance.now(),played=now-lastTap.current<460;lastTap.current=now;
   clearTimeout(timer.current);setMood(played?"play":"joy");
   reactTap(n=>n+1);timer.current=setTimeout(()=>setMood(""),1120);
 };
 useEffect(()=>{
   const target=node.current;
   if(!target||pet.still||isStill())return;
   const abort=new AbortController(), opt={signal:abort.signal,passive:true};
   let raf=0, idle=0, rest=0, lastMoved=performance.now(), latest=null;
   const wake=()=>{
     lastMoved=performance.now();
     if(target.hasAttribute("data-nap")){delete target.dataset.nap;clearTimeout(timer.current);setMood("")}
   };
   awake.current=wake;
   const tick=()=>{
     if(document.hidden||isStill()||document.querySelector("dialog[open],.hub-guide"))return;
     if(performance.now()-lastMoved>45000){target.dataset.nap="";setMood("sleep");return}
     if(performance.now()-lastMoved>6500 && !target.matches(":hover,:focus-within")){
       clearTimeout(rest);target.dataset.curious="";rest=setTimeout(()=>delete target.dataset.curious,850);
     }
   };
   idle=setInterval(tick,9600);
   const pose=(x=0,y=0)=>{
     target.style.setProperty("--look-x",x.toFixed(2)+"px");target.style.setProperty("--look-y",y.toFixed(2)+"px");
     target.style.setProperty("--tilt",(x*.86).toFixed(2)+"deg");
   };
   const reset=()=>{cancelAnimationFrame(raf);raf=0;latest=null;pose()};
   const track=e=>{
     if(e.pointerType==="touch"||document.hidden||isStill())return;
     latest=[e.clientX,e.clientY];
     if(raf)return;
     raf=requestAnimationFrame(()=>{
       raf=0;
       if(!latest||document.querySelector("dialog[open]")||!target.isConnected)return;
       const [x,y]=latest,rect=target.getBoundingClientRect();
       pose(Math.tanh((x-rect.left-rect.width/2)/147)*4.6,Math.tanh((y-rect.top-rect.height/2)/131)*3.5);
       wake();
     });
   };
   const type=e=>{
     if(!e.target.closest?.(".home-composer textarea")||isStill())return;
     wake();const now=performance.now();
     if(now-last.current>4800&&!target.querySelector(".orbit-hop")){
       last.current=now;clearTimeout(timer.current);setMood("focus");timer.current=setTimeout(()=>setMood(""),780);
     }
   };
   document.addEventListener("pointermove",track,opt);document.addEventListener("input",type,opt);
   document.documentElement.addEventListener("pointerleave",reset,opt);window.addEventListener("blur",reset,opt);
   document.addEventListener("visibilitychange",()=>{reset();if(!document.hidden)wake()},opt);
   return ()=>{abort.abort();clearInterval(idle);clearTimeout(rest);awake.current=null;reset()};
 },[hatched,pet.still]);
 useEffect(()=>()=>clearTimeout(timer.current),[]);
 useLayoutEffect(()=>{
   const origin=born.current, el=node.current;
   if(!hatched||!origin||!el)return;
   born.current=null;
   if(isStill()||pet.still)return;
   const b=el.getBoundingClientRect(),dx=origin.x-(b.left+b.width*.5),dy=origin.y-(b.top+b.height*.43);
   el.animate([{opacity:.3,transform:"translate("+dx+"px,"+dy+"px) scale(.48) rotate(-14deg)"},
    {opacity:1,transform:"translate("+dx*.29+"px,"+(dy*.3-43)+"px) scale(1.12) rotate(9deg)",offset:.59},
    {opacity:1,transform:"translate(0,-4px) scale(.94) rotate(-4deg)",offset:.85},
    {opacity:1,transform:"none"}],{duration:860,easing:"cubic-bezier(.13,.74,.31,1)"});
 },[hatched]);
 if(!hatched)return html`<${Egg} s=${egg}/>`;
 const title=L("Налаштувати улюбленця","Customize companion"),
       hi=L("Привітатися","Say hello");
 return html`<div ref=${node} class=${cx("orbit-buddy",pet.still&&"quiet")}>
    <button type="button" class="orbit-greet" aria-label=${pet.name+": "+hi} title=${hi} onClick=${greet}>
     <span key=${tap} class=${mood==="play"?"orbit-shake":mood==="joy"?"orbit-hop":""}><${Portrait} look=${pet.outfits[pet.index]} animate=${!pet.still} mood=${mood} /></span>
    </button>
    <button type="button" class="orbit-caption" aria-haspopup="dialog" aria-label=${pet.name+": "+title} title=${title} onClick=${()=>request("pet")}>
     <strong>${pet.name}</strong><span class="orbit-edit"><${Icon} name="pencil" size=${12}/></span>
    </button>
 </div>`
}


function Editor({finish}){
 const [draft,set]=useState(read), [tab,choose]=useState(-1);
 const look=draft.outfits[draft.index],options=labels[tab],en=getLang()==="en";
 const change=a=>set(old=>({...old,...a}));
 const update=(i,v)=>change({outfits:draft.outfits.map((a,j)=>j===draft.index?a.map((n,k)=>k===i?v:n):a)});
 const add=()=>{
   if(draft.outfits.length>=12)return;
   change({outfits:[...draft.outfits,look.slice()],index:draft.outfits.length});choose(0);
 };

 const commit=()=>{save(draft);finish()};
 const back=L("До колекції","Back to collection"),close=L("Скасувати","Cancel");
 const edit=L("Змінити вигляд","Edit look"), more=L("Створити новий образ","Create a look");
 const dialogName=L("Ваш улюбленець","Your companion");

 return html`<form class="orbit-editor" onSubmit=${e=>{e.preventDefault();commit()}}>
    <header>
     <div>${tab>=0&&html`<button type="button" class="orbit-back" aria-label=${back} title=${back} onClick=${()=>choose(-1)}><${Icon} name="arrow-left" size=${20}/></button>`}</div>
     <h2 id="orbit-title">${dialogName}</h2>
     <button type="button" class="orbit-close" aria-label=${close} title=${close} onClick=${finish}><${Icon} name="x" size=${18}/></button>
    </header>
    <div class="orbit-scroll">
      <div class="orbit-stand" key=${draft.index}><${Portrait} look=${look} animate=${!draft.still&&!isStill()}/></div>
      ${tab<0 ? html`<div class="orbit-collection">
       <label class="orbit-name"><input value=${draft.name} aria-label=${L("Ім’я","Name")} placeholder="Dot" spellcheck="false" maxLength="18" onInput=${e=>change({name:e.currentTarget.value})}/><${Icon} name="pencil" size=${15}/></label>
       <div class="orbit-samples">
        <button class="orbit-add" type="button" disabled=${draft.outfits.length>=12} title=${more} aria-label=${more} onClick=${add}><${Icon} name="plus" size=${23}/></button>
        ${draft.outfits.map((a,i)=>html`<button type="button" class="orbit-outfit" aria-label=${(draft.index===i?edit:L("Образ","Look"))+" "+(i+1)}
         aria-pressed=${draft.index===i} onClick=${()=>i===draft.index?choose(0):change({index:i})}>
         <${Portrait} look=${a} mini=${true} />
         ${i===draft.index&&html`<i><${Icon} name="pencil" size=${11}/></i>`}
        </button>`)}
       </div>
      </div>`:html`<div class="orbit-studio">
        <div class="orbit-tabs" role="group" aria-label=${edit}>
        ${labels.map((a,i)=>html`<button type="button" aria-pressed=${i===tab} onClick=${()=>choose(i)}>${a[en?1:0]}</button>`)}
        </div>
        <div class="orbit-samples" key=${tab} role="group" aria-label=${options[en?1:0]}>
         ${options[en?3:2].map((label,i)=>{
            const demo=[tab===0?i:tab>=2?look[0]:0,tab===1?i:0,tab===2?i:0,tab===3?i:0,tab===4?i:0,tab===4?look[5]:0,look[6],look[7]];
            return html`<button type="button" class=${"orbit-option opt-"+tab} title=${label} aria-label=${label} aria-pressed=${look[tab]===i} onClick=${()=>update(tab,i)}>
              <${Portrait} look=${demo} mini=${true} />
            </button>`;
         })}
        </div>
        ${(tab===2||tab===3)&&look[tab]>0&&html`
           <div class="orbit-colors-desc">${tab===2?L("Колір оправи","Frame color"):L("Колір аксесуара","Accessory color")}</div>
           <div class="orbit-colors orbit-gear-colors" role="group" aria-label=${tab===2?L("Колір оправи","Frame color"):L("Колір аксесуара","Accessory color")}>
           ${gear.map(([fill,shade,uk,english],i)=>html`<button type="button" title=${en?english:uk} aria-label=${en?english:uk}
             aria-pressed=${look[tab===2?7:6]===i} style=${{background:"linear-gradient(136deg,"+fill+","+shade+")"}}
             onClick=${()=>update(tab===2?7:6,i)}></button>`)}
           </div>`}
        <div class="orbit-colors" role="group" aria-label=${L("Колір тіла","Body color")}>
          ${palette.map(([fill,shade,uk,english],i)=>html`<button type="button" title=${en?english:uk} aria-label=${en?english:uk} aria-pressed=${look[5]===i}
             style=${{background:"linear-gradient(142deg,"+fill+" 15%,"+shade+")"}} onClick=${()=>update(5,i)}></button>`)}
        </div>
       </div>`}
    </div>
    <footer><button type="button" class="btn ghost" onClick=${finish}>${close}</button>
     <button class="btn primary orbit-save" type="submit">${L("Зберегти","Save")}</button>
    </footer>
  </form>`
}
export function OrbitSettings({Row}){
 return html`<${Row} icon="play" title=${L("Знайомство з Hub","Meet the Hub")} hint=${L("Автопоказ у вікні програми","A self-playing tour inside Hub")}>
 <button class="btn sm replay-orbit" type="button" onClick=${playGuide}><${Icon} name="play" size=${13}/>${L("Почати огляд","Start guide")}</button>
 </${Row}>`;
}
export function OrbitHost(){
 const [open,setOpen]=useState(false),dlg=useRef(null),previous=useRef(null);
 const done=()=>{
   dlg.current?.close();setOpen(false);
   if(previous.current?.isConnected)previous.current.focus?.({preventScroll:true});
 };
 useLayoutEffect(()=>{
   const listener=e=>{if(e.detail==="pet"&&prefs.get(HATCH,false)===true&&document.querySelector(".home-page"))setOpen(true)};
   window.addEventListener("orbit-open",listener);return ()=>window.removeEventListener("orbit-open",listener)
 },[]);
 useLayoutEffect(()=>{
   const node=dlg.current;if(!node||!open)return;
   previous.current=document.activeElement;
   node.showModal();return ()=>{if(node.open)node.close()};
 },[open]);
 return open?html`<dialog class="orbit-modal orbit-pet" ref=${dlg} aria-labelledby="orbit-title"
   onCancel=${e=>{e.preventDefault();done()}} onClick=${e=>{if(e.target===e.currentTarget)done()}}>
    <${Editor} finish=${done}/>
 </dialog>`:null
}

