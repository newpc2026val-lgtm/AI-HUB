// Original neutral identifiers for the public UI. Not official provider logos.
// Names remain available through the existing model/provider classification. All geometry and colors authored for this Hub candidate.
const IDENTIFIERS = {"workbuddy":{"label":"CB","color":"#775b45"},"alibaba":{"label":"AL","color":"#775b45"},"qwen":{"label":"QW","color":"#6b5d42"},"openai":{"label":"AI","color":"#52647e"},"google":{"label":"GO","color":"#365e6a"},"gemini":{"label":"GE","color":"#365e6a"},"googleg":{"label":"GO","color":"#52647e"},"xai":{"label":"XA","color":"#3d657d"},"minimax":{"label":"MM","color":"#775b45"},"wan":{"label":"WA","color":"#6b556d"},"bytedance":{"label":"BD","color":"#3d657d"},"kling":{"label":"KL","color":"#52647e"},"bfl":{"label":"BF","color":"#556b55"},"luma-ai":{"label":"LU","color":"#455a69"},"anthropic":{"label":"AN","color":"#365e6a"},"mistral":{"label":"MI","color":"#775b45"},"nvidia":{"label":"NV","color":"#365e6a"},"tencent":{"label":"TE","color":"#3d657d"},"zai":{"label":"ZA","color":"#455a69"},"moonshot":{"label":"KI","color":"#365e6a"},"ant-group":{"label":"AG","color":"#3d657d"},"krea":{"label":"KR","color":"#556b55"},"runway":{"label":"RW","color":"#3d657d"},"xiaomi":{"label":"XI","color":"#365e6a"},"stepfun":{"label":"ST","color":"#365e6a"},"meituan":{"label":"MT","color":"#6b556d"},"amazon":{"label":"AM","color":"#3d657d"},"microsoft-ai":{"label":"MS","color":"#6b556d"},"microsoft":{"label":"MS","color":"#556b55"},"recraft":{"label":"RE","color":"#556b55"},"pika":{"label":"PI","color":"#455a69"},"meta":{"label":"ME","color":"#455a69"},"upstage":{"label":"UP","color":"#365e6a"},"ibm":{"label":"IB","color":"#775b45"},"deepseek":{"label":"DS","color":"#3d657d"},"ideogram":{"label":"ID","color":"#556b55"},"shengshu":{"label":"SH","color":"#455a69"},"cohere":{"label":"CO","color":"#3d657d"},"perplexity":{"label":"PX","color":"#365e6a"},"ai21":{"label":"21","color":"#3d657d"},"baidu":{"label":"BA","color":"#365e6a"},"reka":{"label":"RK","color":"#52647e"},"nousresearch":{"label":"NR","color":"#556b55"},"liquid":{"label":"LI","color":"#556b55"},"cerebras":{"label":"CE","color":"#775b45"}};
function tile({label,color}){
  return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="2" width="20" height="20" rx="5" fill="'+color+'"/><text x="12" y="15.4" text-anchor="middle" font-family="Arial, sans-serif" font-size="9.5" font-weight="700" fill="#fff">'+label+'</text></svg>';
}
const cliMark="<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\"><rect x=\"2\" y=\"2\" width=\"20\" height=\"20\" rx=\"5\" fill=\"#256b77\"/><path d=\"m8 8 4 4-4 4m5 0h4\" fill=\"none\" stroke=\"#e3f7fa\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/></svg>"; // Original, non-brand terminal symbol from the RC2 fallback.
export const BRANDS = Object.freeze(Object.fromEntries(Object.entries(IDENTIFIERS).map(([name,data])=>[name,name==="workbuddy"?cliMark:tile(data)])));
const ALIAS = { "alibaba": "qwen", "luma": "luma-ai", "black-forest-labs": "bfl", "x-ai": "xai", "z-ai": "zai", "zhipu": "zai", "thudm": "zai",
  "moonshotai": "moonshot", "google-deepmind": "google", "aistudio": "gemini", "gemini": "gemini", "google": "gemini", "googleg": "googleg",
  "deepseek-ai": "deepseek", "mistralai": "mistral", "meta-llama": "meta", "facebook": "meta", "amazon-nova": "amazon", "anthropic": "anthropic",
  "openai": "openai", "microsoft": "microsoft", "doubao": "bytedance", "seed": "bytedance", "hunyuan": "tencent", "vidu": "shengshu", "kimi": "moonshot" };
export function brandKey(org, name) {
  const o = String(org || "").toLowerCase().trim();
  if (BRANDS[o]) return o;
  if (ALIAS[o] && BRANDS[ALIAS[o]]) return ALIAS[o];
  const n = String(name || "").toLowerCase();
  const guess = [["gpt", "openai"], ["o3", "openai"], ["o4", "openai"], ["dall", "openai"], ["sora", "openai"], ["claude", "anthropic"], ["gemini", "gemini"], ["gemma", "gemini"], ["veo", "gemini"],
    ["imagen", "gemini"], ["grok", "xai"], ["qwen", "qwen"], ["wan", "wan"], ["deepseek", "deepseek"], ["glm", "zai"], ["kimi", "moonshot"], ["minimax", "minimax"],
    ["hailuo", "minimax"], ["mistral", "mistral"], ["llama", "meta"], ["kling", "kling"], ["flux", "bfl"], ["seed", "bytedance"], ["doubao", "bytedance"],
    ["hunyuan", "tencent"], ["nova", "amazon"], ["mimo", "xiaomi"], ["step", "stepfun"], ["ideogram", "ideogram"], ["recraft", "recraft"], ["luma", "luma-ai"],
    ["ray", "luma-ai"], ["runway", "runway"], ["gen-4", "runway"], ["pika", "pika"], ["vidu", "shengshu"], ["ling", "ant-group"], ["longcat", "meituan"],
    ["nemotron", "nvidia"], ["command", "cohere"], ["sonar", "perplexity"], ["ernie", "baidu"], ["phi", "microsoft"], ["mai", "microsoft-ai"]];
  for (const [k, v] of guess) if (n.startsWith(k) || n.includes(k + "-")) return BRANDS[v] ? v : "";
  return "";
}
