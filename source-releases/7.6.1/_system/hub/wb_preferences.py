"""Explicit, Hub-scoped & versioned configuration for the independently installed official CLI.

No command strings, arbitrary argv, URLs, client headers, credentials, config scripts
or environment values in this interface. Controls have concrete CLI/SDK sinks.
"""
from __future__ import annotations
import copy,json,re,threading
from pathlib import Path
from collections import OrderedDict

LOCK=threading.RLock()
SCHEMA=1
G={
 "models":("Моделі та контекст","Models & context"),
 "session":("Чат та виконання","Conversation & execution"),
 "tools":("Інструменти й доступ","Tools & permissions"),
 "memory":("Пам’ять проєкту","Project memory"),
 "official":("Інтерфейс офіційного CLI","Official CLI interface"),
}
FIELDS={}
def field(k,g,uk,en,kind,default,*,options=None,limits=None,description=None,scope="session",sink=None,validate=None):
 d={"key":k,"type":kind,"default":default,"label_uk":uk,"label_en":en,"scope":scope,
 "description_uk":(description or ("",""))[0],"description_en":(description or ("",""))[1]}
 if options is not None:d["options"]=list(options)
 if limits:
  if kind=="integer":d["min"],d["max"]=limits
  if kind=="string":d["max_length"]=limits
 FIELDS[k]=(g,d,sink,validate)
def choice(k,g,u,e,opts,default,**kw):field(k,g,u,e,"select",default,options=opts,**kw)
def boolean(k,g,u,e,default,**kw):field(k,g,u,e,"boolean",default,**kw)
def string(k,g,u,e,default="",length=120,**kw):field(k,g,u,e,"string",default,limits=length,**kw)
def integer(k,g,u,e,default,lo,hi,**kw):field(k,g,u,e,"integer",default,limits=(lo,hi),**kw)
def ctx(s):
 if s in ("auto","default","max"):return True
 m=re.fullmatch(r"([1-9]\d{0,8})([km]?)",s)
 return bool(m and 32000<=int(m[1])*{"":1,"k":1000,"m":1000000}[m[2]]<=128000000)
def compact(s):
 if s=="auto":return True
 m=re.fullmatch(r"([1-9]\d{0,8})([km]?)",s)
 return bool(m and 100000<=int(m[1])*{"":1,"k":1000,"m":1000000}[m[2]]<=1000000)
def native_model(s):
 if s=="":return True
 import wb_catalog
 return wb_catalog.reported_cli_id(s)
def mapcontext(s):
 if not s:return True
 try:
  m=json.loads(s,object_pairs_hook=_unique);return type(m) is dict and len(m)<=24 and all(type(k) is str and bool(k) and native_model(k) and type(v) in (str,int) and ctx(str(v).lower()) for k,v in m.items())
 except (ValueError,TypeError):return False
choice("effort","models","Глибина мислення","Reasoning effort",["auto","minimal","low","medium","high","xhigh","max"],"auto",sink="--effort",description=("Залежить від обраної моделі.","Depends on the selected model."))
string("context_window","models","Вікно контексту","Context window","auto",length=12,validate=ctx,sink="--context-window",description=("auto, default, max або число, наприклад 400k чи 1m. Ліміт задає модель.","auto, default, max or a number such as 400k or 1m. The model sets its limit."))
string("model_contexts","models","Вікна окремих моделей","Per-model context overrides",length=1700,validate=mapcontext,sink="settings.modelContextWindows",description=('Необов’язкова JSON-мапа ID → розмір, наприклад {"glm-5.3":"400k"}.','Optional JSON ID → size map, e.g. {"glm-5.3":"400k"}.'))
boolean("auto_compact","models","Автоскорочення контексту","Compact long conversations automatically",True,sink="settings.autoCompactEnabled")
string("compact_window","models","Межа автоскорочення","Compaction window","auto",length=12,validate=compact,sink="--autocompact",description=("auto або від 100k до 1m токенів.","auto or 100k–1m tokens."))
choice("thinking","models","Режим мислення","Thinking preference",["auto","on","off"],"auto",sink="settings.alwaysThinkingEnabled")
string("fallback_model","models","Резервна модель","Fallback model",length=160,validate=native_model,sink="--fallback-model",description=("Лише за вашим вибором. Порожньо: не замінювати. При перевантаженні резерв може мати іншу ціну.","Opt-in only. Blank: don't switch. A fallback may have a different price."))
string("image_generate_model","models","Модель генерації зображень","Image generation model",length=160,validate=native_model,sink="--text-to-image-model",description=("Точний офіційний ID; зберігання не запускає генерацію.","Exact official ID; saving never generates anything."))
string("image_edit_model","models","Модель редагування зображень","Image editing model",length=160,validate=native_model,sink="--image-to-image-model")
choice("language","session","Мова відповідей CLI","CLI response language",["auto","Українська","English"],"auto",sink="settings.language")
choice("output_style","session","Стиль відповіді","CLI output style",["default","concise"],"default",sink="settings.outputStyle",description=("Для інших встановлених стилів використовуйте штатний вибір CLI.","Use the official CLI selector for other installed styles."))
integer("max_turns","session","Максимум кроків на запит","Maximum turns per request",40,1,200,sink="--max-turns")
boolean("persist_session","session","Зберігати історію в CLI","Persist CLI conversation history",True,sink="--no-session-persistence")
boolean("resume_session","session","Продовжувати цей самий чат","Resume this conversation",True,sink="--resume")
string("additional_instruction","session","Додаткова інструкція","Additional instruction",length=1600,sink="--append-system-prompt",description=("Лише для ваших наступних явних запитів. Не додавайте секретів.","Only for your subsequent explicit requests. Do not enter secrets."))
boolean("git_attribution","session","Авторство CodeBuddy у Git","CodeBuddy Git attribution",True,sink="settings.includeCoAuthoredBy")
choice("permission_mode","tools","Підтвердження дій","Permission mode",["default","plan"],"default",sink="--permission-mode",description=("Стандартні дозволи або лише план. Автоматичних дозволів на команди немає.","Normal prompts or planning. No automatic approval of commands."))
choice("tool_mode","tools","Профіль інструментів CLI","Native tool mode",["default","cli","minimal","ptc","create"],"default",sink="--tool-mode")
TOOLS=("Read","Glob","Grep","WebSearch","WebFetch","TodoWrite","Edit","Write","Bash")
field("tools","tools","Інструменти для нових запитів","Tools for new requests","multiselect",["Read","Glob","Grep","WebSearch"],options=TOOLS,sink="--tools",description=("Не надає дозволів автоматично. Пошук залежить від акаунта та моделі. Порожньо: лише текст.","Does not auto-approve actions. Search availability depends on account and model. Empty: text only."))
boolean("memory_auto","memory","Пам’ять між сесіями","Cross-session auto memory",False,sink="settings.memory.autoMemoryEnabled")
boolean("memory_typed","memory","Категорії пам’яті","Typed memory",True,sink="settings.memory.typedMemory")
boolean("memory_relevance","memory","Добирати релевантні нотатки","Select relevant memories",True,sink="settings.memory.relevanceSelection")
boolean("memory_extract","memory","Виділяти нотатки у фоні після чату","Extract memories after a conversation",False,sink="settings.memory.memoryExtraction",description=("Працює лише з увімкненою пам’яттю; постачальник може врахувати додаткову роботу.","Requires memory; the provider may count additional work."))
boolean("parent_rules","memory","Шукати правила вище робочої папки","Discover rules above the workspace",False,sink="settings.memory.parentDiscovery",description=("За замовчуванням перевіряється лише обрана папка.","Off by default: only the selected workspace is considered."))
for k,u,e,default,n in [("tokens_counter","Показувати токени","Show token counter",False,"showTokensCounter"),("context_indicator","Показувати використання контексту","Always show context usage",False,"showContextUsage"),("turn_duration","Тривалість відповіді","Show turn duration",True,"showTurnDuration"),("prompt_suggestions","Пропонувати наступний запит","Suggest next prompts",False,"promptSuggestionEnabled")]:
 boolean(k,"official",u,e,default,sink="settings."+n,description=("У штатному інтерактивному вікні CLI, відкритому з Hub.","In the official interactive CLI window opened from Hub."))
integer("timeout","session","Час очікування відповіді (с)","Response timeout (seconds)",600,30,3600,scope="hub",sink="Hub subprocess timeout")
integer("retention_days","session","Зберігати допоміжні дані CLI (днів)","CLI auxiliary-data retention (days)",30,1,3650,sink="settings.cleanupPeriodDays",description=("Це параметр для журналів CLI, а не команда видалення особистих чатів.","This configures auxiliary CLI logs; it does not delete chat history."))
boolean("approve_native_search","tools","Дозволити лише вбудований WebSearch без додаткового запиту","Allow native WebSearch without an extra prompt",False,sink="--allowedTools WebSearch",description=("Лише для надісланого вами запиту, якщо WebSearch вибрано вище. Сервіс може обліковувати пошук. Інші інструменти не отримують дозволу.","Only on a submitted request with WebSearch selected. Provider usage may count. Other tools are not approved."))
boolean("stream_preview","session","Показувати фрагменти відповіді під час роботи","Show live response text while running",True,sink="--include-partial-messages",description=("Лише текст відповіді. Дані інструментів і внутрішнє мислення не показуються.","Only response text. Tool contents and internal reasoning are not shown."))
def portable_schema(text):
 if not text:return True
 def allowed(node,depth):
  if depth>5 or type(node) is not dict or not set(node)<={"type","properties","required","items","enum","additionalProperties"}:return False
  t=node.get("type")
  if t not in ("object","string","number","integer","boolean","array","null"):return False
  if "additionalProperties" in node and type(node["additionalProperties"]) is not bool:return False
  if "enum" in node:
   en=node["enum"]
   if type(en) is not list or not 0<len(en)<=32:return False
   if not all(type(x) in (str,bool,int) or x is None for x in en):return False
   if len({json.dumps(x,sort_keys=True,ensure_ascii=True) for x in en})!=len(en):return False
  if t=="object":
   if "items" in node:return False
   props=node.get("properties",{});r=node.get("required",[])
   if type(props) is not dict or len(props)>32 or type(r) is not list or len(r)>32 or not all(type(k) is str and k in props for k in r) or len(set(r))!=len(r):return False
   return all(type(k) is str and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9-]{0,45}",k) and allowed(v,depth+1) for k,v in props.items())
  if any(k in node for k in ("properties","required","additionalProperties")):return False
  if t=="array":return "items" in node and allowed(node["items"],depth+1)
  return "items" not in node
 try:return allowed(json.loads(text,object_pairs_hook=_unique),0)
 except (ValueError,TypeError):return False
string("structured_schema","session","Структурована відповідь (JSON Schema)","Structured response (JSON Schema)",length=2400,validate=portable_schema,sink="--output-format json --json-schema",description=("Порожньо: звичайний текст. Локальна схема типів; без посилань. У цьому режимі результат приходить цілком, без потоку.","Blank: normal text. A local type schema without references; the result arrives at once."))
string("agent_name","tools","Штатний профіль агента CLI","Registered CLI agent profile",length=62,validate=lambda v:not v or bool(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,61}",v)),sink="--agent",description=("Лише точна назва уже встановленого агента. Не створює/не завантажує агентів і не надає їм дозволів.","Exact name of an already registered agent. Does not install agents or grant permissions."))
boolean("brief","session","Штатні повідомлення про перебіг завдання","Native progress-message tool",False,sink="--brief",description=("Відкриває штатний SendUserMessage на час явного запиту. Його підтримка залежить від моделі й вибраних інструментів.","Allows the native SendUserMessage tool for an explicit request; support depends on the model and selected tools."))
CAPS=[
 {"id":"native-account","label_uk":"Акаунт і модель","label_en":"Native account & model","commands":["/login","/logout","/status","/model","/cost","/stats","/upgrade"],"mode":"official_cli","action":"manual-console"},
 {"id":"sessions","label_uk":"Історія, гілки, експорт","label_en":"History, branches & export","commands":["/resume","/branch","/fork","/rewind","/compact","/export"],"mode":"official_cli","action":"manual-console"},
 {"id":"provider","label_uk":"Власні провайдери та моделі","label_en":"Custom models & providers","commands":["/model","/config"],"mode":"official_cli","action":"manual-console","url":"https://www.codebuddy.ai/docs/cli/models"},
 {"id":"tools","label_uk":"Інструменти й дозволи","label_en":"Tools & permissions","commands":["/permissions","/plan","/tool-mode","/context","/memory"],"mode":"official_cli","action":"manual-console"},
 {"id":"extensions","label_uk":"Розширення та агенти","label_en":"Extensions & agents","commands":["/agents","/skills","/plugin","/mcp"],"mode":"official_cli","action":"manual-console"},
 {"id":"local-info","label_uk":"Довідка встановленого CLI","label_en":"Installed CLI reference","commands":["--version","--help"],"mode":"official_cli","action":"manual-console"},
]
TOPICS=("main","version","config","mcp","sandbox","plugin","project","doctor","update","install","cleanup","daemon","ps","logs","attach","kill","stop","rm","respawn","agents","auto-mode")
for i,uk,en,cmd in [
 ("project","Робочі папки й проєкти","Working folders & projects",["/add-dir","/init","/context","/ide","/btw","/goal"]),
 ("sessions-more","Нові та розгалужені сесії","New & branched sessions",["/clear","/new","/resume","/fork","/rewind","/compact","/copy","/export"]),
 ("extended-models","Ролі моделей і медіа","Model variants & media",["/model:lite","/model:reasoning","/model:image-gen","/model:video-gen","/context-window"]),
 ("platform","Режими та діагностика","Modes & diagnostics",["/help","/doctor","/theme","/statusline","/debug","/feedback","/terminal-setup"]),
 ("jobs","Фонові сесії","Background sessions",["/multitask","/agents","/bashes","/todos","/stats"]),
 ("review","Аналіз проєкту","Project review",["/insights","/simplify","/code-review","/verify","/security-review"]),
 ("plugins","Керування доповненнями","Add-on management",["/plugin","/plugin-validate","/reload-plugins","/skills","/mcp","/sandbox"])]:
 CAPS.append({"id":i,"label_uk":uk,"label_en":en,"commands":cmd,"mode":"official_cli","action":"manual-console"})
def _unique(pairs):
 out={}
 for k,v in pairs:
  if k in out:raise ValueError("duplicate key")
  out[k]=v
 return out
def validate(k,v):
 if k not in FIELDS:raise ValueError("Unknown preference")
 _,d,_,rule=FIELDS[k];t=d["type"]
 if t=="boolean":ok=type(v) is bool
 elif t=="integer":ok=type(v) is int and d["min"]<=v<=d["max"]
 elif t=="select":ok=type(v) is str and v in d["options"]
 elif t=="multiselect":ok=type(v) is list and len(v)<=len(d["options"]) and all(type(x) is str and x in d["options"] for x in v) and len(set(v))==len(v)
 elif t=="string":ok=type(v) is str and len(v)<=d["max_length"] and not any(ord(c)<32 for c in v) and not re.search(r"(?i)(?:bearer\s+|(?:sk|ghp|github_pat)[_-][a-z0-9_-]{10,}|(?:api[_-]?key|password|access[_-]?token)\s*[:=])",v)
 else:ok=False
 if not ok or (rule and not rule(v)):raise ValueError("Invalid preference: "+k)
 return copy.deepcopy(v)
def defaults():return {k:copy.deepcopy(r[1]["default"]) for k,r in FIELDS.items()}
def values():
 import wb_cli
 v=defaults()
 with LOCK:
  try:
   p=wb_cli.host_state_file("preferences.json")
   if p.stat().st_size>18000:raise ValueError
   j=json.loads(p.read_text(encoding="utf8"),object_pairs_hook=_unique)
   if type(j) is not dict or type(j.get("schema")) is not int or j["schema"]!=SCHEMA or type(j.get("values")) is not dict:return v
   for k,x in j["values"].items():
    try:v[k]=validate(k,x)
    except ValueError:continue
  except (OSError,ValueError,TypeError):pass
 return v
def update(delta):
 import wb_cli
 if type(delta) is not dict or not delta or len(delta)>len(FIELDS):raise ValueError("Invalid preference changes")
 verified={k:validate(k,v) for k,v in delta.items()}
 with LOCK:
  result=values();result.update(verified)
  wb_cli._write_state(wb_cli.host_state_file("preferences.json"),{"schema":SCHEMA,"values":result})
 return result
CHAT_FIELDS=frozenset(("effort","context_window","auto_compact","compact_window","thinking","permission_mode","max_turns","memory_auto","memory_typed","memory_relevance","memory_extract","parent_rules","persist_session","resume_session","stream_preview"))
PROJECT_FIELDS=frozenset(("memory_auto","memory_typed","memory_relevance","memory_extract","parent_rules"))
UI_FIELDS=frozenset(("tokens_counter","context_indicator","turn_duration","prompt_suggestions"))
def validate_overrides(raw):
 if raw is None:return {}
 if type(raw) is not dict or len(raw)>len(CHAT_FIELDS) or not set(raw)<=CHAT_FIELDS:raise ValueError("Unsupported CodeBuddy task setting")
 return {k:validate(k,v) for k,v in raw.items()}
def effective(opts=None):
 opts=opts if type(opts) is dict else {};v=values()
 overrides=validate_overrides(opts.get("cli_overrides"))
 if v["permission_mode"]=="plan" and overrides.get("permission_mode")=="default":raise ValueError("A task cannot broaden planning-only defaults")
 v.update(overrides)
 if opts.get("_chat_plan") is True:v["permission_mode"]="plan"
 return v
def native_preferences(existing=None,revision=None,engine=None):
 # Route adapter for Hub's known conversation metadata. No raw cwd, CLI session
 # ID, model substitute, argv, or secret is passed as a user-selectable setting.
 if (existing is not None and type(existing) is not dict) or (revision is not None and type(revision) is not dict):raise ValueError("Invalid Hub task settings")
 base=dict(existing or {});base.update(revision or {})
 nested=engine.get("opts") if isinstance(engine,dict) else None
 if isinstance(nested,dict) and "cli_overrides" in nested and "cli_overrides" not in (revision or {}):
  base["cli_overrides"]=nested["cli_overrides"]
 if "cli_overrides" in base:
  base["cli_overrides"]=validate_overrides(base["cli_overrides"])
  effective(base)
 return base
def patch_chat_overrides(existing,delta):
 if type(existing) is not dict or type(delta) is not dict or not delta or len(delta)>len(CHAT_FIELDS) or not set(delta)<=CHAT_FIELDS:raise ValueError("Invalid CodeBuddy task preference patch")
 current=validate_overrides(existing.get("cli_overrides"))
 for key,v in delta.items():
  if v is None:current.pop(key,None)
  else:current[key]=validate(key,v)
 base={**existing,"cli_overrides":current}
 effective(base)
 return base
def revise_chat_preferences(existing,whole=None,patch=None):
 if type(existing) is not dict:raise ValueError("Invalid CodeBuddy task settings")
 if whole is not None and type(whole) is not dict:raise ValueError("Invalid CodeBuddy task settings")
 if type(whole) is dict and "cli_overrides_patch" in whole:
  if set(whole)!={"cli_overrides_patch"} or patch is not None:raise ValueError("Use one exact contextual patch")
  patch=whole;whole=None
 if patch is not None:
  if whole is not None or type(patch) is not dict or set(patch)!={"cli_overrides_patch"}:raise ValueError("Use one exact contextual patch")
  return patch_chat_overrides(existing,patch["cli_overrides_patch"])
 if whole is None:return dict(existing)
 if "cli_overrides" in whole and validate_overrides(whole["cli_overrides"])!=validate_overrides(existing.get("cli_overrides")):raise ValueError("Use a field-specific contextual patch")
 return native_preferences(existing,whole)
def interactive_display_args():
 v=values();return ["--settings",json.dumps({FIELDS[k][2].split(".")[1]:v[k] for k in sorted(UI_FIELDS)},ensure_ascii=True,separators=(",",":"))]
def describe():
 groups=[{"id":g,"label_uk":labels[0],"label_en":labels[1],"fields":[{**d,"workflow":"workspace" if k in PROJECT_FIELDS else "task" if k in CHAT_FIELDS else "native-ui" if k in UI_FIELDS else "default"} for k,(group,d,_,_) in FIELDS.items() if group==g]} for g,labels in G.items()]
 return {"schema":SCHEMA,"groups":groups,"values":values(),"capabilities":copy.deepcopy(CAPS),"reference_topics":list(TOPICS),"task_fields":sorted(CHAT_FIELDS)}
def cli_parts(v,*,interactive=False,simple=False,model=""):
 """Render allowlisted native argv only; no shell, global settings edit, arbitrary endpoint or token."""
 args=[];settings={"disableAllHooks":True}
 for k,w in (("effort","--effort"),("context_window","--context-window"),("compact_window","--autocompact"),("tool_mode","--tool-mode")):
  if v[k] not in ("auto","default") and not (simple and k=="tool_mode"):args += [w,v[k]]
 if v["context_window"]=="default":args+=["--context-window","default"]
 if not simple:
  if v["agent_name"]:args+=["--agent",v["agent_name"]]
  if v["brief"]:args+=["--brief"]
  if v["structured_schema"] and not interactive:args+=["--json-schema",v["structured_schema"]]
  if v["fallback_model"] and not interactive:args+=["--fallback-model",v["fallback_model"]]
  for k,w in (("image_generate_model","--text-to-image-model"),("image_edit_model","--image-to-image-model")):
   if v[k]:args += [w,v[k]]
 if v["model_contexts"]:settings["modelContextWindows"]=json.loads(v["model_contexts"],object_pairs_hook=_unique)
 if v["thinking"]!="auto":settings["alwaysThinkingEnabled"]=v["thinking"]=="on"
 settings["autoCompactEnabled"]=v["auto_compact"]
 if v["language"]!="auto":settings["language"]="Ukrainian" if v["language"]=="Українська" else "English"
 if v["output_style"]!="default":settings["outputStyle"]=v["output_style"]
 settings["cleanupPeriodDays"]=v["retention_days"]
 settings["includeCoAuthoredBy"]=v["git_attribution"]
 settings["memory"]={"autoMemoryEnabled":not simple and v["memory_auto"],"typedMemory":v["memory_typed"],"relevanceSelection":v["memory_relevance"],"memoryExtraction":not simple and v["memory_auto"] and v["memory_extract"],"parentDiscovery":v["parent_rules"] and not simple}
 if interactive:
  for k in ("tokens_counter","context_indicator","turn_duration","prompt_suggestions"):settings[FIELDS[k][2].split(".")[1]]=v[k]
 if not simple and v["additional_instruction"]:args+=["--append-system-prompt",v["additional_instruction"]]
 args+=["--settings",json.dumps(settings,ensure_ascii=True,separators=(",",":"))]
 return args

