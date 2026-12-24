"""Native Telegram workspace. Credentials and irreversible actions stay out of WebEngine."""
import threading
from datetime import datetime
from PySide6.QtCore import Qt,QTimer,Signal
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QBoxLayout,QScrollArea,QFrame,QLabel,QPushButton,QLineEdit,
 QPlainTextEdit,QComboBox,QMessageBox,QSizePolicy,QTabBar)
from .service import Service
from .storage import Vault
from .providers import MODELS,EXAMPLES,Closed
from .panel_style import css,ConsentControl,Selector

TITLE={
 "overview":("Огляд","Overview"),
 "moderation":("Модерація","Moderation"),
 "settings":("Налаштування","Settings"),
}
ROUTES={
 "overview":("overview","overview"), "moderation":("moderation","policy"), "settings":("settings","connections"),
 "rules":("moderation","policy"), "journal":("moderation","journal"), "lab":("settings","lab"),
}
TABS={
 "moderation":(("policy","Правила","Rules"),("journal","Журнал","Journal")),
 "settings":(("connections","Підключення","Connections"),("lab","Моделі","Models")),
}
COPY={
 "off":("Зупинено","Stopped"),"running":("Спостерігає","Watching"),"starting":("Підключення","Connecting"),"paired":("Групу перевірено","Group verified"),"armed":("Видалення увімкнено","Deletion enabled"),"review-mode":("Режим перегляду","Review mode"),
 "would-delete":("Збіг · без видалення","Match · not deleted"),"review":("Потрібна перевірка","Needs review"),"deleted":("Видалено","Deleted"),"not-deleted":("Не видалено; автоматику вимкнено","Not deleted; disarmed"),"permission":("Перевірте права адміністратора","Check administrator rights"),
 "setup":("Перевірте налаштування й підтвердження","Check setup and acknowledgment"),"id":("Введіть числовий ID зі знаком групи","Enter a valid numeric ID"),"token":("Невірний формат токена бота","Invalid bot token format"),"key":("Невірний формат ключа","Invalid key format"),"pair-first":("Спочатку додайте групу","Pair channel and discussion first"),"verify-first":("Спочатку запустіть спостереження та перевірте групу","Start monitoring and verify this group first"),"stop-first":("Спочатку зупиніть спостереження","Stop monitoring first"),
 "http-409":("Токен використовує інший отримувач","Another client is polling this bot"),"webhook-in-use":("Бот вже має webhook; потрібен окремий бот","Bot already has a webhook; use a dedicated bot"),
 "entitlement":("Немає ключів або номера дозволу на живу модерацію NVIDIA","Missing keys or verified NVIDIA production entitlement reference"),"not-linked":("Не підтверджено зв’язок каналу та закритого обговорення","Channel and private discussion pairing not verified"),"one-pair":("Дозволено лише одну пару; відв’яжіть наявну","Only one pair allowed; unpair the existing one"),"busy-keep":("Пропущено: модель зайнята","Kept: model busy"),"stale-kept":("Збережено: дозвіл змінився","Kept: permission changed"),"opt-in-open":("Відкрито згоду учасників","Member opt-in open"),"no-consent":("Пропущено: немає згоди","Skipped: no consent"),"ineligible":("Пропущено: приватність","Skipped: privacy gate"),"consented":("Учасник підтвердив згоду","Member opted in"),"withdrawn":("Учасник відкликав згоду","Member withdrew"),"kept-error":("Збережено: помилка перевірки","Kept: check failed"),"rate-limit":("Збережено: обмеження запитів","Kept: rate limit"),"decisions-off":("Обробку групи вимкнено","Group processing off"),"violation":("Порушення","Violation"),"allow":("Дозволено","Allowed"),"slow-down":("Зачекайте кілька секунд","Wait a few seconds")
}

class Panel(QWidget):
    reply=Signal(str)
    openSettings=Signal()
    def __init__(self,parent,data):
        super().__init__(parent)
        self.setObjectName("tgPanel")
        self.svc=Service(Vault(data))
        self.state=None;self.en=False;self.detail="";self.rows={};self.responsive=[];self.busy=False
        outer=QVBoxLayout(self);outer.setContentsMargins(0,0,0,0);outer.setSpacing(0)
        self.scroll=QScrollArea()
        self.scroll.setObjectName("tgScroll");self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame);self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll)
        self.notice=QLabel()
        self.notice.setObjectName("tgNotice");self.notice.setTextFormat(Qt.PlainText)
        self.notice.setWordWrap(True);self.notice.hide()
        outer.addWidget(self.notice)
        self.refresh=QTimer(self);self.refresh.setInterval(650);self.refresh.timeout.connect(self.dynamic)
        self.reply.connect(self.feedback)

    def t(self,a,b):return b if self.en else a
    def local(self,key):return self.t(*COPY[key]) if key in COPY else self.t("Дія не виконана","Action not completed")
    def feedback(self,msg):
        self.notice.setText(msg);self.notice.setAccessibleName(msg);self.notice.show()
        self.dynamic()
    def guard(self,fn):
        try:fn()
        except Closed as e:self.feedback(self.local(e.kind))
        except Exception:self.feedback(self.local("setup"))
    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.reflow()
    def reflow(self):
        compact=self.width()<640
        if hasattr(self,"canvas"):
            mx=18 if self.width()<430 else 28
            self.canvas.setContentsMargins(mx,24,mx,30)
        if hasattr(self,'content'):
            for item in self.scroll.widget().findChildren(QWidget):
                if item.property('tgField'):item.setMinimumHeight(44 if compact else 40)
        for row in self.responsive:
            row.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
    def showEvent(self,event):
        super().showEvent(event);self.dynamic();self.refresh.start()
    def hideEvent(self,event):
        self.refresh.stop();super().hideEvent(event)

    def text(self,a,b,role="",layout=None):
        w=QLabel(self.t(a,b));w.setTextFormat(Qt.PlainText);w.setWordWrap(True)
        w.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Minimum)
        if role:w.setProperty("tgRole",role)
        where=(layout if layout is not None else self.body)
        if role=="flag":
            w.setMaximumWidth(280);w.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Minimum)
            where.addWidget(w,0,Qt.AlignLeft)
        else:where.addWidget(w)
        return w
    def stack(self,parent):
        col=QVBoxLayout();col.setSpacing(5);parent.addLayout(col);return col
    def row(self,layout,responsive=True):
        w=QBoxLayout(QBoxLayout.LeftToRight);w.setSpacing(8);layout.addLayout(w)
        if responsive:self.responsive.append(w)
        return w
    def label_input(self,layout,w,a,b):
        label=self.text(a,b,"field",layout);label.setBuddy(w)
        w.setAccessibleName(self.t(a,b));w.setMinimumWidth(0);w.setMinimumHeight(40);w.setProperty("tgField",True)
        layout.addWidget(w)
        return w
    def input(self,layout,a,b,*,placeholder=("", ""),secret=False,name=""):
        w=self.label_input(layout,QLineEdit(),a,b)
        w.setPlaceholderText(self.t(*placeholder));w.setMaxLength(200 if secret else 160)
        if name:w.setObjectName(name)
        if secret:
            w.setEchoMode(QLineEdit.Password)
            w.setInputMethodHints(Qt.ImhSensitiveData|Qt.ImhNoPredictiveText)
            w.setContextMenuPolicy(Qt.NoContextMenu)
        return w
    def combo(self,layout,a,b):
        w=Selector(self)
        w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        return self.label_input(layout,w,a,b)
    def button(self,layout,a,b,fn,role="secondary",name=""):
        w=QPushButton(self.t(a,b))
        w.setAccessibleName(w.text());w.setMinimumHeight(40);w.setProperty("tgField",True)
        w.setProperty("tgRole",role)
        if name:w.setObjectName(name)
        w.clicked.connect(lambda _:self.guard(lambda:(fn(),self.dynamic())))
        layout.addWidget(w)
        return w
    def separator(self,layout):
        line=QFrame();line.setProperty("tgRole","rule");layout.addWidget(line)
    def group(self,a,b,desc=None,surface=False):
        frame=QFrame()
        g=QVBoxLayout(frame);g.setSpacing(10)
        if surface:
            g.setContentsMargins(17,16,17,16);frame.setProperty("tgRole","surface")
        else:g.setContentsMargins(0,0,0,0)
        self.text(a,b,"group",g)
        if desc:self.text(*desc,"muted",g)
        self.body.addWidget(frame)
        return g
    def disclosure(self,layout,a,b,fill):
        w=QPushButton()
        w.setMinimumHeight(38);w.setProperty("tgRole","link")
        w.setCheckable(True);box=QWidget();column=QVBoxLayout(box)
        column.setContentsMargins(0,3,0,4);column.setSpacing(9);fill(column)
        def update(open):
            w.setText(self.t(a,b)+("  −" if open else "  +"))
            w.setAccessibleName(self.t(a,b));box.setVisible(open)
        w.toggled.connect(update);layout.addWidget(w,0,Qt.AlignLeft);layout.addWidget(box);update(False)
    def check(self,layout,a,b):
        w=ConsentControl(self.t(a,b));layout.addWidget(w);return w

    def present(self,kind,en,theme,reduced):
        if kind not in ROUTES:return
        old=self.state
        self.state=(kind,en,theme,reduced)
        if old and old[:2]==self.state[:2]:
            if old[2]!=theme:self.setStyleSheet(css(theme))
            return
        self.en=en;self.rows={};self.responsive=[];self.notice.hide()
        removed=self.scroll.takeWidget()
        if removed:removed.deleteLater()
        root=QWidget();root.setObjectName("tgCanvas")
        self.canvas=QVBoxLayout(root);self.canvas.setSpacing(0)
        self.canvas.setAlignment(Qt.AlignTop|Qt.AlignHCenter)
        wrap=QWidget();wrap.setObjectName("tgContent")
        wrap.setMaximumWidth(900);wrap.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Minimum)
        layout=QVBoxLayout(wrap);layout.setContentsMargins(0,0,0,0);layout.setSpacing(9)
        self.canvas.addWidget(wrap);self.scroll.setWidget(root)
        section,detail=ROUTES[kind]
        self.text("Чат-бот Telegram","Telegram Chatbot","appLabel",layout)
        self.text(*TITLE[section],"headline",layout)
        if section=="moderation":
            self.text("Керуйте правилами групи й переглядайте дії бота.","Manage the discussion policy and review bot events.","intro",layout)
        if section=="settings":
            self.text("Ключі й проби моделей не відкривають доступ до Telegram-коментарів.","Keys and model tests do not open access to Telegram comments.","intro",layout)
        layout.addSpacing(7)
        self.content=QVBoxLayout();self.content.setSpacing(0)
        if section in TABS:
            tabs=QTabBar();tabs.setObjectName("tgTabs")
            tabs.setAccessibleName(self.t(*TITLE[section]));tabs.setExpanding(False);tabs.setUsesScrollButtons(False)
            for _,a,b in TABS[section]:tabs.addTab(self.t(a,b))
            tabs.setCurrentIndex(next(i for i,row in enumerate(TABS[section]) if row[0]==detail))
            tabs.currentChanged.connect(lambda idx:self.select(TABS[section][idx][0]))
            layout.addWidget(tabs,0,Qt.AlignLeft);layout.addSpacing(7)
        layout.addLayout(self.content)
        self.setStyleSheet(css(theme))
        self.select(detail,entry=False)

    def route_targets(self,whole=True):
        from route_motion import layout_nodes
        wrap=self.scroll.widget().findChild(QWidget,"tgContent")
        heads=[x for x in layout_nodes(wrap.layout()) if x.property("tgRole") in ("appLabel","headline","intro") or x.objectName()=="tgTabs"] if whole and wrap else []
        return heads+layout_nodes(self.body)

    def select(self,detail,entry=True):
        while (item:=self.content.takeAt(0)) is not None:
            w=item.widget()
            if w:w.hide();w.deleteLater()
        self.detail=detail;self.rows={};self.responsive=[];self.notice.hide()
        page=QWidget();self.body=QVBoxLayout(page);self.body.setContentsMargins(0,0,0,0);self.body.setSpacing(17)
        self.content.addWidget(page)
        getattr(self,detail)()
        self.reflow()
        self.scroll.verticalScrollBar().setValue(0)
        self.dynamic(initial=True)
        if entry:
            from route_motion import reveal_route
            reveal_route(self,(self.state[0],detail),lambda:self.route_targets(False),self.state[-1] is True)

    def overview(self):
        s=self.svc
        g=self.group("Стан бота","Bot status",surface=True)
        self.rows["status"]=self.text("","","flag",g)
        self.text("Бот перевіряє нові прямі коментарі до дописів одного каналу в його закритій групі. Він не відповідає від вашого імені.",
                  "The bot reviews new direct comments on one channel in its private discussion group. It never replies as you.","muted",g)
        self.rows["next"]=self.text("","","muted",g)
        res=self.row(g)
        self.rows["setup"]=self.button(res,"Налаштувати підключення","Configure connections",
                                        self.openSettings.emit,"primary","tgSetup")
        self.rows["start"]=self.button(res,"Почати спостереження","Start monitoring",s.start,"primary","tgStart")
        self.rows["stop"]=self.button(res,"Зупинити бота","Stop bot",s.stop,name="tgStop")
        g=self.group("Канал і група обговорень","Channel and discussion",
          ("Додайте бота адміністратором каналу й групи. Право видалення потрібне лише у групі.","Add the bot as admin in both chats. Delete permission is needed only in the discussion."))
        pair_body=QWidget();pg=QVBoxLayout(pair_body);pg.setContentsMargins(0,0,0,0);pg.setSpacing(9);g.addWidget(pair_body)
        self.rows["pairFields"]=pair_body
        r=self.row(pg);v=self.stack(r);u=self.stack(r)
        channel=self.input(v,"ID каналу","Channel ID",placeholder=("−100…","−100…"),name="tgChannel")
        cid=self.input(u,"ID групи обговорень","Discussion group ID",placeholder=("−100…","−100…"),name="tgDiscussion")
        challenge=self.input(pg,"Код прив’язки","Pairing code",placeholder=("Дійсний 5 хвилин","Expires in 5 minutes"),name="tgPairCode")
        challenge.setReadOnly(True);self.rows["pairCode"]=challenge
        self.rows["pair"]=self.button(pg,"Створити код прив’язки","Create pairing code",
                                      lambda:(challenge.setText(s.pair(cid.text(),channel.text())),self.dynamic()),"primary","tgPair")
        self.text("Запустіть спостереження й надішліть код у цю групу зі свого акаунта адміністратора.",
                  "Start monitoring, then send the code to that group from your administrator account.","muted",pg)
        g=self.group("Перевірена група","Verified discussion")
        self.rows["noGroup"]=self.text("Автовидалення вимкнено. Перевірена група з’явиться тут.",
                                        "Automatic deletion is off. The verified discussion will appear here.","muted",g)
        group_body=QWidget();gb=QVBoxLayout(group_body);gb.setContentsMargins(0,0,0,0);gb.setSpacing(9);g.addWidget(group_body)
        self.rows["groupFields"]=group_body
        box=self.group_picker(gb)
        self.rows["deletion"]=self.text("","","flag",gb)
        r=self.row(gb)
        def arm():
            key=int(self.group_key(box));active=key in s.info()["armed"]
            if active:s.arm(key,False);self.dynamic();return
            if self.confirm(("Увімкнути автовидалення?","Enable automatic deletion?"),
                            ("Видаляти нові повідомлення в цій групі за впевненим рішенням Gemini? Це незворотно.",
                             "Delete future comments in this group when Gemini is confident? This cannot be undone.")):
                s.arm(key,True);self.dynamic()
        self.rows["arm"]=self.button(r,"Увімкнути видалення…","Enable deletion…",arm,"danger","tgArm")
        self.rows["unpair"]=self.button(r,"Відв’язати групу…","Unpair group…",lambda:self.unpair(box),name="tgUnpair")
    def confirm(self,title,copy):
        box=QMessageBox(self)
        box.setWindowTitle(self.t(*title));box.setTextFormat(Qt.PlainText);box.setText(self.t(*copy))
        box.setIcon(QMessageBox.Warning)
        yes=box.addButton(self.t("Підтвердити","Confirm"),QMessageBox.AcceptRole)
        no=box.addButton(self.t("Скасувати","Cancel"),QMessageBox.RejectRole)
        box.setDefaultButton(no);box.setEscapeButton(no);box.exec()
        return box.clickedButton() is yes
    def unpair(self,box):
        key=self.group_key(box)
        if self.confirm(("Відв’язати групу?","Unpair this group?"),
                       ("Поточна прив’язка і згода учасників перестануть діяти.",
                        "The current pairing and member consent will no longer apply.")):
            self.svc.forget_group(key);self.dynamic()
    def group_picker(self,layout):
        w=self.combo(layout,"Група обговорень","Discussion group")
        self.rows["groupChoice"]=w
        w.currentIndexChanged.connect(lambda _:self.dynamic())
        return w
    def group_key(self,box):
        key=box.currentData()
        if key is None:raise Closed("pair-first")
        return key

    def policy(self):
        s=self.svc
        g=self.group("Політика групи","Discussion policy",
            ("NVIDIA відбирає підозрілі коментарі. Лише для них Gemini приймає рішення. Якщо один сервіс недоступний, коментар залишається.",
             "NVIDIA screens for suspicious comments. Only those reach Gemini for a decision. If either service fails, the comment stays."))
        groups=self.group_picker(g)
        r=self.row(g)
        models=self.combo(self.stack(r),"Модель рішення","Decision model")
        for mid in MODELS:models.addItem(mid.replace("gemini-decision-","Gemini Decision "),mid)
        profiles=self.combo(self.stack(r),"Мовне правило","Language rule")
        profiles.addItem(self.t("Сильна нецензурна лексика","Strong profanity"),"profanity")
        profiles.addItem(self.t("Груба лексика","Coarse language"),"coarse")
        ref=self.input(g,"Підтвердження NVIDIA","NVIDIA entitlement",
            placeholder=("Номер дозволу або угоди (не ключ)","Agreement reference (not an API key)"))
        self.text("Ключ для прототипів NVIDIA не дає дозволу на живу модерацію. Потрібен окремий дозвіл на цей сервіс.",
                  "A prototype NVIDIA key does not authorize live moderation. This endpoint requires separate permission.","muted",g)
        c=self.check(g,"Маю придатний безоплатний проєкт Google без білінгу.",
                        "I have an eligible unbilled Google project.")
        e=self.check(g,"Це закрита група 18+. Регіон і умови сервісів дозволяють обробку.",
                        "This is a private 18+ discussion. Our region and the terms permit this use.")
        def rules_info(l):
            self.text("Учасник вводить /hub_join, читає умови й окремо підтверджує NVIDIA та Google. Згода діє до 24 годин. /hub_leave відкликає згоду.",
                      "A member uses /hub_join, reads the notice and accepts NVIDIA and Google separately. Consent lasts up to 24 hours. /hub_leave withdraws it.","muted",l)
            self.text("Перевіряються лише короткі безособові фрази зі словника. Посилання, цитати, вкладення й відповіді іншим людям пропускаються. Імена, ідентифікатори й історія не передаються.",
                      "Only short, impersonal phrases from the limited vocabulary qualify. Links, quotes, attachments and replies to others are skipped. No names, IDs or history are sent.","muted",l)
            self.text("Поріг порушення 97%. Google може використовувати такі дані для вдосконалення та людського перегляду. Не для розповсюдження в ЄЕЗ, Швейцарії та Великій Британії або споживчих сервісів.",
                      "Violation threshold: 97%. Google may use submitted text for product improvement and human review. Not for EEA, Swiss or UK distribution, or consumer services.","muted",l)
        self.disclosure(g,"Умови передачі й згода","Data sharing and consent",rules_info)
        def bind():
            if not c.isChecked() or not e.isChecked() or s.info()["status"]!="running":raise Closed("setup")
            s.policy(self.group_key(groups),models.currentData(),profiles.currentData(),"en" if self.en else "uk",True,ref.text().strip())
            self.feedback(self.t("Бот приймає індивідуальні запити /hub_join. Видалення вмикається окремо.",
                                 "The bot accepts individual /hub_join requests. Deletion is enabled separately."))
        r=self.row(g)
        self.rows["enable"]=self.button(r,"Дозволити запити згоди","Enable member opt-in",bind,"primary")
        self.rows["disable"]=self.button(r,"Зупинити перевірку","Disable for this group",
                         lambda:(s.policy(self.group_key(groups),MODELS[0],"profanity","uk",False),
                                 self.feedback(self.t("Перевірку групи вимкнено.","Group processing stopped."))))
        self.separator(self.body)
        g=self.group("Винятки","Exceptions",("Адміністратори та наведені користувачі не перевіряються.","Administrators and listed users are exempt."))
        ex=self.input(g,"ID користувачів через кому","User IDs separated by commas")
        ex.setMaxLength(800);ex.setText(", ".join(map(str,s.info()["exempt"])))
        self.button(g,"Зберегти винятки","Save exemptions",lambda:(s.exempt([x.strip() for x in ex.text().split(",") if x.strip()]),
                    self.feedback(self.t("Винятки збережено. Видалення вимкнено.","Exemptions saved. Automated deletion is off."))))

    def connections(self):
        s=self.svc;d=s.info()
        g=self.group("Бот Telegram","Telegram bot",
            ("Ключі зберігаються на цьому ПК через Windows DPAPI. Порожнє поле не змінює збережений ключ.",
             "Keys stay in Windows DPAPI storage on this PC. A blank field preserves the saved key."))
        owner=self.input(g,"Ваш числовий Telegram ID","Your numeric Telegram ID")
        owner.setText(d["owner"])
        def stored(yes):return ("Збережено на цьому ПК","Saved on this PC") if yes else ("Не збережено","Not saved")
        token=self.input(g,"Токен BotFather","BotFather token",placeholder=stored(d["token"]),secret=True)
        self.separator(self.body)
        g=self.group("Постачальники моделей","Model providers",
             ("Ці ключі не надають права передавати коментарі. Умови й згода учасників налаштовуються окремо.",
              "These keys do not grant permission to send comments. Configure terms and member consent separately."))
        gg=self.input(g,"Ключ Google AI Studio","Google AI Studio key",placeholder=stored(d["google"]),secret=True)
        nv=self.input(g,"Ключ NVIDIA Build","NVIDIA Build key",placeholder=stored(d["nvidia"]),secret=True)
        def sync():
            info=s.info()
            for field,k in [(token,"token"),(gg,"google"),(nv,"nvidia")]:
                field.clear();field.setPlaceholderText(self.t(*stored(info[k])))
        def save():
            s.credentials(owner.text(),token.text(),gg.text(),nvidia=nv.text());sync()
            self.feedback(self.t("Підключення збережено на цьому ПК.","Connections saved on this PC."))
        def reset():
            if self.confirm(("Очистити підключення?","Clear connections?"),
                            ("Локальні ключі та прив’язку групи буде видалено.","Local keys and the group pairing will be removed.")):
                s.credentials(owner.text() or "1",forget=True);owner.clear();sync()
                self.feedback(self.t("Ключі та прив’язку видалено.","Keys and pairing removed."))
        r=self.row(g)
        self.button(r,"Зберегти на цьому ПК","Save on this PC",save,"primary")
        self.button(r,"Очистити підключення…","Clear connections…",reset)
        self.text("Токен не відкриває особистий Telegram. Наявний webhook не змінюється.",
                  "The token cannot access your personal Telegram. An existing webhook is never replaced.","muted")

    def lab(self):
        s=self.svc
        from .triage import fixture
        g=self.group("Демонстрація без ключів","Demo without keys",
            ("Вбудовані відповіді показують, як працюють обидва етапи. Немає мережевих запитів чи дій у Telegram.",
             "Built-in responses show both stages. This makes no network requests or changes in Telegram."),surface=True)
        scenario=self.combo(g,"Сценарій","Scenario")
        for k,a,b in (("clean","Звичайний коментар","Ordinary comment"),("border","Невпевнений скринінг","Uncertain screen"),("suspicious","Підозрілий коментар","Suspicious comment")):
            scenario.addItem(self.t(a,b),k)
        def demo():
            a,b,c=fixture(scenario.currentData())
            self.feedback(self.t("Демо: ","Demo: ")+a+"  →  "+b+"  →  "+self.local(c))
        self.button(g,"Відтворити сценарій","Run scenario",demo,name="tgDemo")
        self.separator(self.body)
        g=self.group("Проба моделі","Model test",
            ("Проба звертається до вибраного сервісу лише із вбудованим прикладом. Коментарі Telegram недоступні.",
             "The test sends only a built-in example to the selected provider. It cannot read Telegram comments."))
        catalog=s.catalog()
        model=self.combo(g,"Модель","Model")
        for mid in MODELS:model.addItem(mid.replace("gemini-decision-","Gemini Decision "),mid)
        for mid,v in catalog.items():model.addItem("MistralEmber · "+v.get("name",mid),mid)
        model.setCurrentIndex(max(0,model.findData(s.info()["model"])))
        effort=self.combo(g,"Рівень мислення","Reasoning level")
        sample=self.combo(g,"Вбудований приклад","Built-in example")
        for key,value in EXAMPLES.items():sample.addItem(value,key)
        consent=self.check(g,"Підтверджую придатний безоплатний проєкт Google або тариф Ember для проби.",
                            "I confirm an eligible unbilled Google project or the Ember pricing for this test.")
        def provider_info(l):
            self.text("Стандартна квота Google: 200 запитів/хв, 50 000 вхідних токенів/хв, 10 000 запитів/добу. Реальні ліміти залежать від проєкту. Тариф не визначається за ключем.",
                      "Standard Google quota: 200 RPM, 50,000 input TPM, 10,000 RPD. Actual limits vary by project. A key does not reveal the plan.","muted",l)
            self.text("Google може використовувати вводи безоплатного API для вдосконалення. Не для сервісів, доступних неповнолітнім; для розповсюдження в ЄЕЗ, Швейцарії та Великій Британії потрібна платна версія.",
                      "Google may use free-tier inputs for product improvement. Not for services likely to be accessed by minors. Client distribution in the EEA, Switzerland or the UK requires paid services.","muted",l)
        self.disclosure(g,"Квоти та умови сервісів","Provider quotas and terms",provider_info)
        def preview(*_):
            mid=model.currentData();opts=catalog.get(mid,{}).get("efforts") or []
            effort.clear()
            if opts:
                for val in opts:effort.addItem(val,val)
                effort.setCurrentIndex(max(0,effort.findData(catalog[mid].get("default_effort"))))
            else:effort.addItem(self.t("Не підтримується цією моделлю","Not supported by this model"),"")
            effort.setEnabled(bool(opts));consent.setChecked(False)
        model.currentIndexChanged.connect(preview)
        # Rendering a tab or restoring its selection may not write the vault.
        model.activated.connect(lambda _:self.guard(lambda:s.model(model.currentData())))
        preview()
        def test():
            if not consent.isChecked() or self.busy:raise Closed("setup")
            mid,ex,ef=model.currentData(),sample.currentData(),effort.currentData()
            self.busy=True;consent.setChecked(False)
            self.feedback(self.t("Очікуємо відповідь моделі…","Waiting for the model…"))
            en=self.en
            def worker():
                try:
                    val,prob=s.lab(mid,ex,ef,True)
                    msg=COPY.get(val,("Перевірка завершилася","Test complete"))[int(en)]+(f" · {prob:.0%}" if prob is not None else "")
                except Exception as e:msg=COPY.get(e.kind if isinstance(e,Closed) else "error",
                    ("Пробу не завершено","Test did not complete"))[int(en)]
                finally:self.busy=False
                try:self.reply.emit(msg)
                except RuntimeError:pass
            threading.Thread(target=worker,name="HubSyntheticModelTest",daemon=True).start()
        self.button(g,"Надіслати лише цей приклад","Send this example only",test,"primary")

    def journal(self):
        g=self.group("Останні події","Recent events",
            ("До 100 записів у пам’яті, без тексту, імен та ID авторів. Після закриття Hub журнал очищається.",
             "Up to 100 in-memory events, with no message text, names or sender IDs. The journal clears when Hub closes."))
        log=QPlainTextEdit();log.setReadOnly(True);log.setMinimumHeight(205)
        log.setAccessibleName(self.t("Журнал модерації","Moderation journal"))
        g.addWidget(log);self.rows["journal"]=log

    def dynamic(self,initial=False):
        if not self.isVisible() and not initial:return
        d=self.svc.info();rs=self.rows
        running=d["status"]=="running";working=running or d["status"]=="starting"
        pair_ready=bool(d["owner"] and d["token"] and not d["groups"] and not d["pair"])
        if "status" in rs:
            status=self.local(d["status"])+("  ·  Bot "+d["bot"] if d["bot"] and working else "")
            if rs["status"].text()!=status:rs["status"].setText(status)
            has_creds=bool(d["owner"] and d["token"])
            can_start=not working and bool(d["groups"] or d["pair"])
            next_text=self.t("Додайте токен BotFather і свій Telegram ID.",
                             "Add a BotFather token and your Telegram ID.") if not has_creds else (
                self.t("Створіть код, щоб перевірити пару каналу й обговорення.",
                       "Create a code to verify the channel and discussion pair.") if pair_ready else "")
            if rs["next"].text()!=next_text:rs["next"].setText(next_text)
            rs["next"].setVisible(bool(next_text))
            rs["setup"].setVisible(not has_creds)
            rs["start"].setVisible(can_start);rs["start"].setEnabled(can_start)
            rs["stop"].setVisible(working);rs["stop"].setEnabled(working)
            rs["pairFields"].setVisible(has_creds and not bool(d["groups"]))
            rs["groupFields"].setVisible(bool(d["groups"]));rs["noGroup"].setVisible(not bool(d["groups"]))
            rs["pair"].setEnabled(pair_ready)
            if not d["pair"] and rs["pairCode"].text():rs["pairCode"].clear()
            rs["pair"].setToolTip("" if pair_ready else self.t("Спочатку збережіть ID і токен або відв’яжіть наявну групу.",
                                                                 "Save the ID and token or unpair the existing discussion first."))
        w=rs.get("groupChoice");k=None
        if w is not None:
            keys=list(d["groups"])
            expected=keys or [None]
            if [w.itemData(i) for i in range(w.count())]!=expected:
                prior=w.currentData();w.blockSignals(True);w.clear()
                if keys:
                    for key in keys:w.addItem(str(key),key)
                    w.setCurrentIndex(max(0,w.findData(prior)))
                else:w.addItem(self.t("Групу ще не прив’язано","No discussion paired"),None)
                w.blockSignals(False)
            w.setEnabled(bool(keys));k=w.currentData()
        k=int(k) if k else None
        armed=k in d["armed"]
        if "deletion" in rs:
            label=rs["deletion"];value=self.local("armed" if armed else "review-mode")
            if label.text()!=value:
                label.setText(value);label.setProperty("deletionArmed",str(armed).lower())
                label.style().unpolish(label);label.style().polish(label)
            button=rs["arm"];action=self.t("Вимкнути видалення","Disable deletion") if armed else self.t("Увімкнути видалення…","Enable deletion…")
            if button.text()!=action:button.setText(action);button.setAccessibleName(action)
            button.setEnabled(armed or (running and k in d["policies"]))
            rs["unpair"].setEnabled(k is not None)
        if "enable" in rs:
            rs["enable"].setEnabled(running and k is not None)
            rs["disable"].setEnabled(k is not None and k in d["policies"])
        if "journal" in rs:
            txt="\n".join(datetime.fromtimestamp(ts).strftime("%H:%M:%S")+"    "+self.local(code)+("   "+cid if cid else "") for ts,code,cid in d["events"])
            log=rs["journal"]
            if log.toPlainText()!=txt:
                offset=log.verticalScrollBar().value()
                log.setPlainText(txt);log.verticalScrollBar().setValue(offset)
    def suspend(self):pass
    def dispose(self):self.svc.stop()
