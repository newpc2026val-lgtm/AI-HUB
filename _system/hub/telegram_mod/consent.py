"""Short-lived explicit consents. Both, in one discussion, are needed before first transmission."""
from .providers import MODELS
TTL=86400
NOTICE={
"uk":"Добровільна перевірка коментарів (18+, 24 год). 1: ваші нові короткі безособові коментарі обмеженого словника можуть передаватися NVIDIA Nemotron Decision 8B. 2: лише позначені ним фрази можуть передаватися вибраній Google Gemini Decision. Ні імена, ні ID, ні допис каналу провайдерам не надсилаються. Кожен провайдер може зберігати й використовувати вміст для вдосконалення сервісу; Google допускає людський перегляд. Не надавайте особисту чи конфіденційну інформацію. Підсумок Gemini може призвести до видалення. Потрібні обидві окремі згоди. Без них коментар не перевіряється та не видаляється. Відкликати обидві: /hub_leave у цьому обговоренні; уже передані дані не відкликаються.",
"en":"Optional comment moderation (18+, 24h). 1: your own new short, impersonal vocabulary-limited comments may be submitted to NVIDIA Nemotron Decision 8B. 2: only suspicious phrases may then go to Google Gemini Decision. Neither provider receives names, IDs or channel posts. Each provider may retain or use input to improve its services; Google may have people review it. Do not share personal or confidential content. A final Gemini decision may remove the comment. Both separate consents are required; without both, nothing is sent or deleted. Withdraw both with /hub_leave in this discussion. Past submissions cannot be recalled."}
def notice(lang,model,policy):
    if model not in MODELS:raise ValueError("model")
    return NOTICE["en" if lang=="en" else "uk"]+"\n"+model+" · "+({"profanity":"Strong profanity / Сильна лайка","coarse":"Coarse language / Груба лексика"}[policy])
