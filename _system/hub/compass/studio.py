"""Skyline native desktop. Pages contain no WebChannel slots or remote commands."""
from __future__ import annotations
import threading,os
from PySide6.QtWidgets import QFileDialog,QCheckBox,QPushButton,QBoxLayout
from .display import ScreenBar,Markers,Constellation,KeyRoute
from .upstream import Snapshot,match_label
from PySide6.QtCore import QObject,Qt,Signal,QTimer,QRect,QPoint
from PySide6.QtGui import QImage,QPixmap,QShortcut,QKeySequence
from PySide6.QtWidgets import (QApplication,QWidget,QStackedLayout,QScrollArea,QFrame,QComboBox,
          QLineEdit,QPlainTextEdit,QDialog,QMessageBox,QListWidget,QLabel)
from .engine import MODELS,TITLES,Problem,local,discover,propose,request_for,clean
from .memory import Vault,links,recall,ReadOnlyFolder
from .widgets import Select,theme,Graph,Hold,model_options,efforts,lay,row,label,btn,card

ERROR={
 'normal':('Віднови звичайний розмір вікна й розмісти його на одному екрані.','Restore the window to normal size on one screen.'),

 'invalid':('Перевір текст або відповідь моделі.','Check the task or model response.'),
 'unsupported':('Ця дія недоступна.','This action is unavailable.'),
 'key':('Перевір ключ API.','Check the API key.'),
 'provider':('Сервіс не відповів. Перевір з’єднання й доступ до моделі.','Check your connection and model access.'),
 'quota':('Перевищено ліміт провайдера.','Provider quota reached.'),
 'catalog':('Ця модель недоступна для ключа. Вибери іншу.','This model is unavailable with that key. Choose another.'),
 'arithmetic':('Введи вираз із двома числами, наприклад 17 × 4.','Enter an expression with two numbers, e.g. 17 × 4.'),
 'zero':('На нуль ділити не можна.','Cannot divide by zero.'),
 'sensitive':('Схоже на приватні дані. Вилучи їх із тексту.','Remove sensitive information from the text.'),
 'cancel':('Зупинено.','Stopped.'),
 'stale':('Вікно змінилося. Вибери його знову.','The window changed. Select it again.'),
 'target':('Немає доступу до вибраного вікна.','Selected window is unavailable.'),
 'timeout':('Вікно не відповідає. Спробуй ще раз.','The window is not responding. Try again.'),
 'uia':('Не вдалося прочитати елементи цього вікна.','Could not inspect the controls in this window.'),
 'capture':('Вікно не підтримує локальне прев’ю.','This window cannot provide a local preview.'),
 'name':('Спробуй іншу коротку назву без спеціальних символів.','Use a shorter title without special characters.'),
 'body':('Введи текст нотатки.','Add a note body.'),
 'duplicate':('Назва вже є. Створи іншу або відкрий її зі списку.','That note exists. Open it from the list or change the name.'),
 'conflict':('Нотатку змінено ззовні. Перевір текст перед збереженням.','The note changed elsewhere. Check the text before saving.'),
 'long':('Ліміт: 180 нотаток до 48 КіБ кожна.','Limit: 180 notes up to 48 KiB each.'),
 'unsafe':('Доступ відхилено. Перевір папку сховища.','Storage is unavailable. Check the vault folder.'),
}

class Studio(QWidget):
    done=Signal(int,object,str)
    def __init__(self,window,private_data,profile):
        super().__init__(window)
        self.setObjectName('Compass');self.setAttribute(Qt.WA_StyledBackground)
        self.repo=Vault(private_data,profile);self.main_repo=self.repo
        self.keyroute=KeyRoute(self);self.marks=[];self.undo_plan=None;self.snapshot=None;self.desktop=None
        self.space=QTimer(self);self.space.setInterval(360);self.space.setSingleShot(True)
        self.space.timeout.connect(self.compose)
        self.skin=None;self.active='';self.op=0;self.busy=False;self.runner=None;self.popup=None
        self.cancelled=threading.Event();self.plan=None;self.actions=[];self.processing=None
        self.body=lay(self,gap=0);self.pages=None
        self.done.connect(self.finish,Qt.QueuedConnection)
        self.escape=QShortcut(QKeySequence('Esc'),self);self.escape.setContext(Qt.WidgetWithChildrenShortcut)
        self.escape.activated.connect(self.abort)
        self.pulse=QTimer(self);self.pulse.setSingleShot(True);self.pulse.timeout.connect(self.timeout)
    def t(self,uk,en):return en if self.en else uk
    def message(self,k):return self.t(*ERROR.get(k,('Не вдалося завершити дію.','Could not finish this action.')))
    def present(self,kind,en,dark,reduced):
        self.dark=dark;self.reduced=reduced;self.en=en
        if self.skin!=(en,dark,reduced):
            draft=None
            if self.pages is not None:
                draft=(self.task.text(),self.model.currentData(),self.level.currentData())
                notes=(self.name.text(),self.note.toPlainText(),self.current_note,self.changed) if self.repo is self.main_repo else ('','',None,False)
                self.suspend();self.body.removeWidget(self.pages);self.pages.hide();self.pages.deleteLater()
            self.skin=(en,dark,reduced);self.setStyleSheet(theme(dark))
            self.columns=[];self.pages=QWidget();self.stack=QStackedLayout(self.pages);self.stack.setContentsMargins(0,0,0,0)
            self.body.addWidget(self.pages);self.control();self.vault();self.browser();self.settings()
            self.theme_status();self.reflow()
            if draft:
                self.task.setText(draft[0]);self.model.setCurrentIndex(max(0,self.model.findData(draft[1])))
                self.level.setCurrentIndex(max(0,self.level.findData(draft[2])))
                self.name.setText(notes[0]);self.note.setPlainText(notes[1]);self.current_note=notes[2];self.changed=notes[3]
                self.name.setReadOnly(bool(self.current_note))
                self.notestatus.setText(self.t('Не збережено.','Unsaved.') if self.changed else self.t('Локальне сховище.','Local vault.'))
        if kind!=self.active:
            if self.active:self.abort(True)
            self.active=kind
            self.stack.setCurrentIndex({'control':0,'memory':1,'browser':2,'options':3}[kind])
            if kind in ('control','browser'):
                if kind=='control':self.show_browser(False)
                else:self.show_browser(True)
                if kind=='control' and self.hotkey.isChecked() and not self.keyroute.enable():
                    self.hotkey.setChecked(False);self.theme_status()
                if kind=='control':
                    self.hold.setFocus(Qt.OtherFocusReason)
                else:self.keyroute.stop()
            else:self.keyroute.stop()
            if kind=='options':self.sync_settings()
            if kind=='memory':self.refresh_notes();self.vault_state()
    def adaptive(self,*items,threshold=605):
        line=row(*items);self.columns.append((line,threshold))
        return line
    def reflow(self):
        for line,boundary in getattr(self,'columns',[]):
            direction=QBoxLayout.TopToBottom if self.width()<boundary else QBoxLayout.LeftToRight
            if line.direction()!=direction:line.setDirection(direction)
    def resizeEvent(self,event):
        super().resizeEvent(event);self.reflow()
    def page(self,title,subtitle):
        outer=QScrollArea();outer.setObjectName('Panes');outer.setWidgetResizable(True)
        stage=QWidget();stage.setObjectName('Stage')
        outer.setWidget(stage);self.stack.addWidget(outer)
        v=lay(stage,gap=16,pad=24);v.setAlignment(Qt.AlignTop)
        v.addWidget(label(title,'title'));v.addWidget(label(subtitle,'quiet'))
        return v
    def control(self):
        t=self.t
        outer=QScrollArea();outer.setObjectName('Panes');outer.setWidgetResizable(True)
        stage=QWidget();stage.setObjectName('Stage');outer.setWidget(stage);self.stack.addWidget(outer)
        q=lay(stage,gap=13,pad=23);q.setAlignment(Qt.AlignTop)
        self.art=Constellation(self);q.addWidget(self.art)
        first=card(q,17)
        self.hold=Hold(t('Екран  ·  Пробіл','Screen  ·  Space'),self.compose)
        self.target=Select();self.target.setMinimumWidth(96);self.target.setMinimumContentsLength(5)
        self.target.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.target.addItem(t('Вибрати вікно','Choose a window'),None)
        self.target.setAccessibleName(t('Цільове вікно','Target window'))
        self.target.currentIndexChanged.connect(self.switched)
        self.pick=btn(t('Знайти вікна','Find windows'),self.refresh_windows)
        self.peek=btn(t('Знімок','Preview'),self.preview);self.peek.hide()
        first.addLayout(self.adaptive((self.target,1),self.pick,self.peek,threshold=545))
        self.task=QLineEdit();self.task.setObjectName('task');self.task.setMaxLength(600);self.task.setClearButtonEnabled(True)
        self.task.setPlaceholderText(t('Що зробити у вибраному вікні?','What should I do in the selected window?'))
        self.task.setAccessibleName(t('Завдання','Task'));self.task.returnPressed.connect(self.submit)
        self.task.textEdited.connect(lambda _:self.abort(True))
        self.go=btn(t('Виконати  ↵','Run  ↵'),self.submit,'primary')
        first.addLayout(row((self.task,1),self.go))
        self.model=Select();model_options(self.model,self.en)
        self.level=Select();efforts(self.level,self.model.currentData(),self.en)
        self.model.currentIndexChanged.connect(self.change_model)
        self.stopbtn=btn(t('Стоп  ·  Esc','Stop  ·  Esc'),self.abort);self.stopbtn.hide()
        first.addLayout(row((self.model,3),(self.level,2)))
        self.note_cloud=label('','quiet');self.note_cloud.hide();first.addWidget(self.note_cloud)
        self.hotkey=QCheckBox(t('Ctrl + Alt + Пробіл','Ctrl + Alt + Space'))
        self.hotkey.setToolTip(t('Виклик з іншого вікна, поки активний Skyline.','Summon from another window while Skyline is active.'))
        self.hotkey.setStyleSheet('QCheckBox{font:9pt "Segoe UI";color:'+('#aabdd5' if self.dark else '#556477')+';}')
        self.hotkey.toggled.connect(self.toggle_key)
        first.addLayout(self.adaptive(self.hold,None,self.hotkey))
        self.commands=lay(None,False,6)
        self.samples=[]
        for cmd in (t('Покажи кнопки','Show buttons'),t('Вікно ліворуч','Window left'),t('По центру','Center')):
            b=btn(cmd,lambda s=cmd:self.example(s),'chip');self.commands.addWidget(b);self.samples.append(b)
        self.commands.addStretch();self.columns.append((self.commands,580));q.addLayout(self.commands)
        guide=card(q,18)
        self.result=label(t('Вибери вікно або запитай модель.','Choose a window or ask a model.'),'headline')
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse);guide.addWidget(self.result)
        self.hint=label(t('Вікна й нотатки залишаються на ПК.','Windows and notes stay on your device.'),'quiet');guide.addWidget(self.hint)
        self.review=btn(t('Підтвердити','Confirm'),self.commit,'primary');self.review.hide()
        self.undo=btn(t('Повернути розмір','Undo layout'),self.undo_layout);self.undo.hide()
        self.recallbtn=btn(t('Пов’язані нотатки','Related notes'),self.related,'link')
        guide.addLayout(self.adaptive(self.review,self.stopbtn,self.undo,None,threshold=740))
        guide.addLayout(row(self.recallbtn,None));self.options=label('','quiet');q.addWidget(self.options);q.addStretch()
    def zone(self):
        screens=QApplication.screens()
        return next((x for x in screens if x.name()==self.desktop),self.screen())
    def show_browser(self,value):
        t=self.t
        if value:
            self.options.setText(t('Chrome та Edge · лише панель браузера.','Chrome and Edge · browser toolbar only.'))
        else:
            self.options.setText(t('Windows · Калькулятор, Блокнот, Chrome та Edge. Лише вибране вікно.','Windows · Calculator, Notepad, Chrome and Edge. Selected window only.'))
    def toggle_key(self,on):
        if not on:self.keyroute.stop();return
        if self.active!='control' or not self.keyroute.enable():
            self.hotkey.setChecked(False)
            self.status(self.t('Комбінація недоступна.','Shortcut unavailable.'))
    def browser(self):
        t=self.t
        q=self.page(t('Браузер','Browser'),t('Chrome та Microsoft Edge. Не читає текст сторінок, історію чи адресний рядок.',
                 'Chrome and Microsoft Edge. No page text, browsing history or address bar access.'))
        pane=card(q,20)
        pane.addWidget(label(t('Панель браузера','Browser toolbar'),'headline'))
        pane.addWidget(label(t('Вибери відкрите вікно. Перевір, де знаходяться кнопки, або відкрий порожню вкладку.',
                    'Select an open window. Locate toolbar buttons or open a blank tab.'),'quiet'))
        self.btarget=Select();self.btarget.addItem(t('Вибрати браузер','Choose browser'),None)
        self.btarget.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);self.btarget.setMinimumContentsLength(5)
        self.bpick=btn(t('Знайти','Find'),self.refresh_windows)
        pane.addLayout(row((self.btarget,1),self.bpick))
        self.btarget.currentIndexChanged.connect(self.browser_changed)
        self.bquery=QLineEdit();self.bquery.setObjectName('task');self.bquery.setMaxLength(110)
        self.bquery.setPlaceholderText(t('Наприклад: покажи кнопку «Назад»','Try: show Back'))
        self.bquery.returnPressed.connect(self.browser_submit)
        self.bquery.textEdited.connect(lambda _:self.abort(True))
        self.bgo=btn(t('Далі  ↵','Go  ↵'),self.browser_submit,'primary')
        pane.addLayout(row((self.bquery,1),self.bgo))
        self.bmap=btn(t('Показати кнопки','Show buttons'),lambda:self.browser_submit('show buttons'))
        self.bnew=btn(t('+ Нова вкладка','+ New tab'),lambda:self.browser_submit('new tab'))
        pane.addLayout(self.adaptive(self.bmap,self.bnew,None,threshold=554))
        guide=card(q,18)
        self.bresult=label(t('Вибери браузер.','Choose a browser.'),'headline')
        self.bhint=label('','quiet');guide.addWidget(self.bresult);guide.addWidget(self.bhint)
        self.breview=btn(t('Підтвердити','Confirm'),self.commit,'primary');self.breview.hide()
        self.bstop=btn(t('Стоп','Stop'),self.abort);self.bstop.hide()
        guide.addLayout(self.adaptive(self.breview,self.bstop,None,threshold=505))
        q.addWidget(label(t('Лише Windows UI Automation. Розширення та доступ до всіх сайтів не потрібні. Якщо браузер не відкриває доступ до кнопки, дія не виконується.',
                    'Windows UI Automation only. No extension or all-sites permissions. If the control is not exposed, the action is unavailable.'),'quiet'))
        q.addStretch()
    def browser_changed(self,*args):
        self.abort(True);self.status(self.btarget.currentText())
    def browser_submit(self,cmd=None):
        if self.active!='browser' or self.busy:return
        self.abort(True)
        try:
            if cmd:self.bquery.setText(cmd)
            self.prepare(local(self.bquery.text()))
        except Problem as e:self.status(self.message(str(e)))
    def settings(self):
        t=self.t
        q=self.page(t('Налаштування Skyline','Skyline settings'),t('Текстовий режим · без мікрофона й транскрипції.','Text only · no microphone or transcription.'))
        b=card(q,19);b.addWidget(label(t('Модель і мислення','Model and thinking'),'headline'))
        self.smodel=Select();model_options(self.smodel,self.en)
        self.slevel=Select();efforts(self.slevel,'local',self.en)
        b.addLayout(row((self.smodel,3),(self.slevel,2)))
        self.smodel.currentIndexChanged.connect(self.setmodel);self.slevel.currentIndexChanged.connect(self.setlevel)
        self.provider=label('','quiet');b.addWidget(self.provider)
        self.catalog=btn(t('Перевірити доступні моделі','Check available models'),self.check_catalog)
        b.addLayout(row(self.catalog,None))
        b.addWidget(label(t('Ключ вводиться в окремому діалозі лише на один запит. Для моделі доступні тільки її власні рівні мислення.',
               'Keys are entered separately for one request. Only supported thinking levels are shown.'),'quiet'))
        display=card(q,19);display.addWidget(label(t('Екран командної панелі','Command bar display'),'headline'))
        self.screens=Select();self.screens.addItem(t('Поточний екран Hub','Current Hub display'),None)
        for i,x in enumerate(QApplication.screens(),1):
            g=x.geometry();self.screens.addItem(t('Екран ','Display ')+str(i)+f'   ·   {g.width()} × {g.height()}',x.name())
        self.screens.setCurrentIndex(max(0,self.screens.findData(self.desktop)))
        self.screens.currentIndexChanged.connect(lambda *_:setattr(self,'desktop',self.screens.currentData()))
        display.addWidget(self.screens)
        display.addWidget(label(t('Утримуй пробіл на екрані керування. Для виклику з іншої програми можна ввімкнути Ctrl + Alt + Пробіл на час роботи. Esc скасовує дію.',
           'Hold Space in Control. For access from other apps, enable Ctrl + Alt + Space for this session. Esc cancels.'),'quiet'))
        q.addLayout(row(btn(t('Ліцензії й авторство','Licenses and attribution'),self.licenses,'link'),None));q.addStretch()
    def licenses(self):
        from .notices import NOTICE
        dlg=QDialog(self);dlg.setWindowTitle('OpenSky  /  agent-desktop')
        b=lay(dlg,pad=14);txt=QPlainTextEdit();txt.setReadOnly(True);txt.setPlainText(NOTICE)
        b.addWidget(txt);b.addWidget(btn('OK',dlg.accept));dlg.resize(680,520);self.popup=dlg
        try:dlg.exec()
        finally:dlg.deleteLater();self.popup=None
    def setmodel(self,*args):
        if self.active!='options' or self.smodel.currentIndex()<0:return
        self.model.setCurrentIndex(self.smodel.currentIndex());self.sync_settings()
    def setlevel(self,*args):
        if self.active=='options' and self.slevel.currentIndex()>=0:self.level.setCurrentIndex(self.slevel.currentIndex())
    def sync_settings(self):
        self.smodel.blockSignals(True);self.slevel.blockSignals(True)
        self.smodel.setCurrentIndex(self.model.currentIndex())
        efforts(self.slevel,self.model.currentData(),self.en);self.slevel.setCurrentIndex(self.level.currentIndex())
        self.smodel.blockSignals(False);self.slevel.blockSignals(False)
        self.theme_status()
    def theme_status(self):
        family=MODELS[self.model.currentData()].family
        self.provider.setText({'local':self.t('Без API. Локальні команди та арифметика.','No API. Local commands and arithmetic.'),
            'mistral':'Mistral AI  ·  api.mistral.ai','gemini':'Google AI Studio  ·  generativelanguage.googleapis.com'}[family])
        self.catalog.setEnabled(family!='local' and not self.busy)
    def check_catalog(self):
        family=MODELS[self.model.currentData()].family
        if family not in ('mistral','gemini') or self.active!='options' or self.busy:return
        d=QDialog(self);d.setWindowTitle('Mistral' if family=='mistral' else 'Google AI Studio')
        v=lay(d,pad=16);v.addWidget(label(self.t('Надіслати лише запит на перевірку каталогу? Ключ не зберігається.','Request the model list only? No key is saved.'),'quiet'))
        key=QLineEdit();key.setEchoMode(QLineEdit.Password);key.setPlaceholderText('API key');key.setMaxLength(256);v.addWidget(key)
        v.addLayout(row(btn(self.t('Скасувати','Cancel'),d.reject),btn(self.t('Перевірити','Check'),d.accept,'primary')))
        d.resize(410,160);self.popup=d
        try:
            if not d.exec() or self.active!='options':return
            secret=key.text().strip()
        finally:key.clear();d.deleteLater();self.popup=None
        def got(values):
            self.provider.setText(', '.join(MODELS[k].label for k in values) or self.message('catalog'))
        self.run(lambda stop:discover(family,secret,stop),got,self.t('Перевіряю каталог…','Checking catalog…'),32000)
    def example(self,text):
        self.abort(True);self.task.setText(text);self.task.setFocus()
    def change_model(self,*args):
        self.abort(True);key=self.model.currentData()
        if key not in MODELS:return
        efforts(self.level,key,self.en)
        self.note_cloud.setVisible(key!='local')
        self.note_cloud.setText(self.t('Після підтвердження передається лише текст завдання. Ключ потрібен для одного запиту. Можлива оплата API.',
                    'Only the task text is sent after your confirmation. A one-use key is required. API fees may apply.'))
    def status(self,msg,hint=''):
        if self.active=='options':
            self.provider.setText(msg);return
        result,detail=(self.bresult,self.bhint) if self.active=='browser' else (self.result,self.hint)
        result.setText(msg);detail.setText(hint);detail.setVisible(bool(hint))
    def chosen(self):return (self.btarget if self.active=='browser' else self.target).currentData()
    def review_control(self):return self.breview if self.active=='browser' else self.review
    def stop_control(self):return self.bstop if self.active=='browser' else self.stopbtn
    def keyPressEvent(self,e):
        if self.active=='control' and e.key()==Qt.Key_Space and not e.modifiers() and not e.isAutoRepeat():
            self.space.start();e.accept();return
        super().keyPressEvent(e)
    def keyReleaseEvent(self,e):
        if e.key()==Qt.Key_Space and not e.isAutoRepeat():self.space.stop()
        super().keyReleaseEvent(e)
    def switched(self,*args):
        self.abort(True);self.undo_plan=None;self.undo.hide()
        target=self.target.currentData()
        self.peek.setVisible(bool(target and target.kind in ('calc','notepad')))
        self.status(self.t('Вікно вибрано.','Window selected.'),self.target.currentText())
    def compose(self):
        if self.busy or self.popup or self.active!='control' or not self.isVisible():return
        o=ScreenBar(self);self.popup=o
        if self.window().testAttribute(Qt.WA_DontShowOnScreen):o.setAttribute(Qt.WA_DontShowOnScreen)
        try:
            ok=o.exec()
            if ok:chosen=(o.model.currentIndex(),o.effort.currentIndex(),o.box.text())
        finally:self.popup=None;o.deleteLater()
        if ok and self.active=='control' and self.isVisible():
            self.model.setCurrentIndex(chosen[0]);self.level.setCurrentIndex(chosen[1])
            self.task.setText(chosen[2]);self.submit()
    def lock(self,yes):
        self.busy=yes
        for w in (self.task,self.go,self.pick,self.target,self.peek,self.model,self.hold,self.review,self.recallbtn):
            w.setEnabled(not yes)
        self.level.setEnabled(not yes and self.level.count()>1)
        for w in self.samples:w.setEnabled(not yes)
        for w in (self.bquery,self.bgo,self.btarget,self.bmap,self.bnew,self.bpick,self.breview,self.smodel,self.screens,self.undo):
            w.setEnabled(not yes)
        self.slevel.setEnabled(not yes and self.slevel.count()>1)
        self.catalog.setEnabled(not yes and self.model.currentData()!='local')
        self.stop_control().setVisible(yes or bool(self.actions))
    def abort(self,quiet=False):
        self.cancelled.set();self.op+=1;self.processing=None;self.pulse.stop()
        self.plan=None;self.actions=[];self.made=0;self.snapshot=None
        for mark in self.marks:mark.close();mark.deleteLater()
        self.marks=[];self.space.stop()
        if hasattr(self,'breview'):self.breview.hide();self.bstop.hide()
        if hasattr(self,'review') and hasattr(self,'catalog'):
            self.review.hide();self.lock(False)
            if not quiet:self.status(self.message('cancel'))
        if self.popup:self.popup.reject()
    def suspend(self):
        self.keyroute.stop();self.active='';self.abort(True)
        if self.repo is not self.main_repo and hasattr(self,'catalog'):
            self.repo=self.main_repo;self.current_note=None;self.all_notes=[];self.names.clear();self.name.clear();self.note.clear()
            self.changed=False;self.location.clear();self.graph.set([],[],'',self.dark)
        if hasattr(self,'hotkey'):self.hotkey.setChecked(False)
        if hasattr(self,'btarget'):
            self.btarget.blockSignals(True)
            while self.btarget.count()>1:self.btarget.removeItem(1)
            self.btarget.setCurrentIndex(0);self.btarget.blockSignals(False)
            self.breview.hide();self.bstop.hide()
        self.undo_plan=None
        if hasattr(self,'undo'):self.undo.hide()
        if hasattr(self,'target'):
            self.target.blockSignals(True)
            while self.target.count()>1:self.target.removeItem(1)
            self.target.setCurrentIndex(0);self.target.blockSignals(False);self.peek.hide()
    def timeout(self):
        self.abort(True);self.status(self.message('timeout'))
    def run(self,fn,callback,title,maxms=10000):
        if self.busy or self.active not in ('control','browser','options'):return
        if self.runner is not None and self.runner.is_alive():
            self.status(self.t('Чекаю завершення попередньої дії.','Waiting for the previous request to finish.'));return
        self.lock(True);self.op+=1;self.processing=callback
        self.cancelled=threading.Event();stop=self.cancelled;stamp=self.op
        self.status(title);self.pulse.start(maxms)
        def work():
            res=None;reason=''
            try:res=fn(stop)
            except Problem as exc:reason=str(exc)
            except Exception:reason='target'
            if stop.is_set():return
            try:self.done.emit(stamp,res,reason)
            except RuntimeError:pass
        self.runner=threading.Thread(target=work,name='Skyline · local',daemon=True)
        self.runner.start()
    def finish(self,stamp,res,reason):
        if stamp!=self.op or self.active not in ('control','browser','options'):return
        self.runner=None;self.pulse.stop();self.lock(False)
        cb=self.processing;self.processing=None
        if reason:
            self.abort(True);self.status(self.message(reason));return
        try:cb(res)
        except (Problem,ValueError,TypeError) as error:
            self.abort(True);self.status(self.message(str(error)))

    def refresh_windows(self):
        from . import windows
        self.abort(True)
        browser=self.active=='browser';box=self.btarget if browser else self.target
        self.undo_plan=None;self.undo.hide()
        def got(items):
            items=[w for w in items if not browser or w.kind in ('chrome','edge')]
            box.blockSignals(True)
            while box.count()>1:box.removeItem(1)
            for i,w in enumerate(items):
                description=self.t(*TITLES[w.kind])+'  ·  '+str(i+1)
                if sum(x.kind==w.kind for x in items)>1:
                    try:
                        import win32gui
                        windows.verify(w)
                        x,y,r,b=win32gui.GetWindowRect(w.container)
                        description+=f'   ·   {r-x} × {b-y}   /   {x}, {y}'
                    except Exception:continue
                box.addItem(description,w)
            box.setCurrentIndex(0);box.blockSignals(False);self.peek.hide()
            self.status(self.t('Вибери потрібне вікно.','Choose your window.') if items else
                self.t('Відкрий підтримуване вікно й повтори пошук.','Open a supported window and try again.'))
            if items:box.showPopup()
        self.run(lambda stop:windows.windows(),got,self.t('Шукаю вікна…','Looking for windows…'))
    def ask(self,title,text):
        msg=QMessageBox(self);msg.setWindowTitle(title);msg.setTextFormat(Qt.PlainText);msg.setText(text)
        ok=msg.addButton(self.t('Продовжити','Continue'),QMessageBox.AcceptRole)
        cancel=msg.addButton(self.t('Скасувати','Cancel'),QMessageBox.RejectRole);msg.setDefaultButton(cancel)
        self.popup=msg
        try:msg.exec();return msg.clickedButton()==ok
        finally:self.popup=None;msg.deleteLater()
    def preview(self):
        from . import windows
        target=self.target.currentData()
        if not target or target.kind not in ('calc','notepad') or self.busy:return
        self.abort(True)
        if not self.ask(self.t('Знімок: ','Preview: ')+self.target.currentText(),self.t(
          'Показати вибране вікно лише на цьому ПК, включно з видимим текстом? Знімок не буде збережено чи надіслано.',
          'Show the selected window including visible text on this PC only? The image will not be saved or sent.')):return
        def show(x):
            w,h,b=x
            dlg=QDialog(self);dlg.setWindowTitle(self.t('Локальне прев’ю','Local preview'))
            panel=lay(dlg,pad=14);view=QLabel()
            img=QImage(b,w,h,w*4,QImage.Format_RGB32)
            view.setPixmap(QPixmap.fromImage(img).scaled(420,500,Qt.KeepAspectRatio,Qt.SmoothTransformation));panel.addWidget(view)
            panel.addWidget(btn(self.t('Закрити','Close'),dlg.accept));self.popup=dlg
            try:dlg.exec()
            finally:self.popup=None;dlg.deleteLater()
            self.status(self.t('Прев’ю закрито.','Preview closed.'))
        self.run(lambda stop:windows.preview(target,stop),show,self.t('Читаю вибране вікно…','Reading the selected window…'))
    def cloud(self,task,model,level):
        family=MODELS[model].family
        request_for(model,level,task)
        dialog=QDialog(self);dialog.setObjectName('Keys');dialog.setWindowTitle(MODELS[model].label);dialog.setStyleSheet(theme(self.dark))
        dialog.setMinimumWidth(min(480,max(290,self.screen().availableGeometry().width()-40)))
        b=lay(dialog,pad=22)
        b.addWidget(label(self.t('Надіслати цей текст?','Send this text?'),'headline'))
        b.addWidget(label(self.t('Запит до API може коштувати грошей. Спершу перевіримо доступні моделі. Вміст вікон і нотатки залишаться на ПК.',
                            'API requests may cost money. Available models will be checked first. Your windows and notes stay on this device.'),'quiet'))
        preview=QPlainTextEdit();preview.setReadOnly(True);preview.setPlainText(task);preview.setMaximumHeight(118);b.addWidget(preview)
        key=QLineEdit();key.setEchoMode(QLineEdit.Password);key.setMaxLength(256)
        key.setPlaceholderText(('Mistral' if family=='mistral' else 'Google AI Studio')+' · API key')
        key.setAccessibleName('API key');b.addWidget(key)
        b.addWidget(label(self.t('Hub використає ключ один раз і не збереже його.','Hub uses the key once and does not save it.'),'quiet'))
        b.addLayout(row(None,btn(self.t('Скасувати','Cancel'),dialog.reject),btn(self.t('Надіслати','Send'),dialog.accept,'primary')))
        self.popup=dialog
        try:
            if not dialog.exec() or self.active!='control':return
            secret=key.text().strip()
        finally:
            key.clear();self.popup=None;dialog.deleteLater()
        if secret and secret in task:raise Problem('sensitive')
        def query(stop):
            allowed=discover(family,secret,stop)
            if model not in allowed:return None,allowed
            return propose(model,level,task,secret,allowed,stop),allowed
        def receive(data):
            plan,allowed=data
            if not plan:
                self.status(self.message('catalog'),', '.join(MODELS[k].label for k in allowed));return
            self.prepare(plan)
        self.run(query,receive,self.t('Перевіряю модель і готую пропозицію…','Checking the model and preparing a proposal…'),50000)
    def submit(self):
        if self.busy or self.active!='control' or not self.isVisible():return
        self.abort(True)
        try:
            task=clean(self.task.text())
            key=self.model.currentData()
            if key=='local':self.prepare(local(task))
            else:self.cloud(task,key,self.level.currentData())
        except Problem as exc:self.status(self.message(str(exc)))
    def prepare(self,plan):
        self.plan=plan
        if plan.action=='answer':
            self.status(plan.text,self.t('Відповідь моделі. Дій не виконано.','Model response. Nothing was executed.'));return
        target=self.chosen()
        if not target:
            if plan.action=='calculate':
                self.status(plan.text+' = '+plan.result,self.t('Результат обчислено на цьому ПК.','Calculated on this device.'))
            else:self.status(self.t('Спочатку вибери вікно.','Choose a window first.'),plan.text)
            return
        if plan.action=='layout':
            if self.active!='control':raise Problem('unsupported')
            from . import windows
            def positioned(layout):
                self.actions=[layout]
                self.review.setText(self.t('Розмістити','Arrange'));self.review.setAccessibleName(self.review.text());self.review.show()
                names={'left':('Ліворуч','Left'),'right':('Праворуч','Right'),'center':('По центру','Center')}
                self.status(self.t(*names[plan.text])+'  ·  '+self.target.currentText(),
                            self.t('Зміниться лише розмір і положення вибраного вікна.','Only the selected window will move and resize.'))
                self.stopbtn.show()
            self.run(lambda stop:windows.plan_placement(target,plan.text),positioned,self.t('Перевіряю розмір…','Checking size…'));return
        if plan.action=='new_tab' and target.kind not in ('chrome','edge'):raise Problem('unsupported')
        if plan.action=='calculate' and target.kind!='calc':
            self.status(plan.text+' = '+plan.result,self.t('Для натискання клавіш вибери Калькулятор.','Select Calculator to press keys.'));return
        from . import windows
        self.run(lambda stop:windows.inspect(target,stop),self.read_controls,self.t('Знаходжу елементи Windows…','Finding Windows controls…'))
    def read_controls(self,refs):
        self.snapshot=Snapshot(self.chosen(),refs)
        if self.plan.action in ('point','map','new_tab'):
            if self.plan.action=='map':
                if not refs:self.status(self.t('Немає доступних кнопок.','No supported buttons found.'));return
                self.actions=list(self.snapshot.refs)[:24]
                self.status(self.t('Карта кнопок','Button map'),'   ·   '.join(str(i)+' '+r.label for i,r in enumerate(list(self.snapshot.refs.values())[:24],1)))
            else:
                ref=match_label(refs,self.plan.text)
                if ref is None or (self.plan.action=='new_tab' and not ref.native_tab):
                    self.status(self.t('Немає однозначного збігу.','No unique match.'),', '.join(x.label for x in refs)[:280]);return
                token=next(k for k,v in self.snapshot.refs.items() if v==ref)
                self.actions=[token]
                if self.plan.action=='new_tab':
                    self.status(self.t('Відкрити порожню вкладку?','Open a blank tab?'),self.t(*TITLES[self.chosen().kind])+'   ·   '+ref.label)
                else:self.status(ref.label,self.t('Лише підсвітка, без натискання.','Highlight only. No click.'))
            b=self.review_control();self.stop_control().show()
            b.setText(self.t('Нова вкладка','New tab') if self.plan.action=='new_tab' else self.t('Підсвітити','Highlight'))
            b.setAccessibleName(b.text());b.show();return
        if self.plan.action!='calculate':raise Problem('unsupported')
        seq=self.plan.keys()
        if not all(sum(r.key==k for r in refs)==1 for k in seq):
            self.status(self.t('Вибери стандартний режим Калькулятора.','Select standard Calculator mode.'),self.plan.text+' = '+self.plan.result);return
        self.actions=[next(token for token,r in self.snapshot.refs.items() if r.key==key) for key in seq]
        self.made=0;self.next_action()
    def next_action(self):
        self.stopbtn.setVisible(bool(self.actions));self.review.setVisible(bool(self.actions))
        if not self.actions:
            self.status(self.t('Натискання надіслано.','Key presses sent.'),self.t('Перевір результат у Калькуляторі.','Check the result in Calculator.'));return
        title=self.t('Натиснути','Press')+'  '+self.snapshot.refs[self.actions[0]].label
        self.review.setText(title);self.review.setAccessibleName(title)
        self.status(self.plan.text+' = '+self.plan.result,
               self.t('Це очікуваний результат. Почни з 0. Кожну клавішу підтверджуєш окремо. ',
                      'This is the expected result. Start at 0. Confirm each key separately. ')+str(self.made+1)+' / '+str(len(self.plan.keys())))
    def commit(self):
        if not self.actions or self.busy or self.active not in ('control','browser') or not self.isVisible():return
        from . import windows
        target=self.chosen()
        if not target:return
        action=self.plan.action
        if action=='layout':
            plan=self.actions[0]
            if plan.target!=target:return
            self.actions=[];self.review.hide()
            def stored(undo):
                self.undo_plan=undo;self.undo.show()
                self.status(self.t('Вікно розміщено.','Window arranged.'))
            self.run(lambda stop:windows.apply_placement(plan,stop),stored,self.t('Розміщую вікно…','Arranging…'));return
        snap=self.snapshot;tokens=tuple(self.actions)
        if action in ('map','point','new_tab'):
            self.actions=[];self.review_control().hide();self.stop_control().hide()
            def verify(stop):
                live=windows.inspect(target,stop)
                refs=[snap.resolve(tok,target,live) for tok in tokens]
                if action=='new_tab':
                    if len(refs)!=1 or not refs[0].native_tab:raise Problem('stale')
                    windows.invoke_tab(target,refs[0],stop)
                return refs
            def show(refs):
                if action=='new_tab':
                    self.status(self.t('Натиснуто «Нова вкладка».','New tab button pressed.'));return
                self.status(self.t('Підсвічено елементи','Controls highlighted'),', '.join(v.label for v in refs)[:240])
                rects=[r.rect for r in refs]
                for old in self.marks:old.close();old.deleteLater()
                self.marks=[]
                for screen in QApplication.screens():
                    mark=Markers(screen,rects)
                    if self.window().testAttribute(Qt.WA_DontShowOnScreen):mark.setAttribute(Qt.WA_DontShowOnScreen)
                    if mark.points:mark.show();self.marks.append(mark)
                    else:mark.deleteLater()
            self.run(verify,show,self.t('Повторно перевіряю елементи…','Rechecking controls…'));return
        if action!='calculate' or target.kind!='calc':return
        def invoke(stop):
            ref=snap.resolve(tokens[0],target,windows.inspect(target,stop))
            return windows.invoke_one(target,ref,stop)
        def consumed(refs):
            self.actions.pop(0);self.made+=1;self.next_action()
        self.run(invoke,consumed,self.t('Одна клавіша…','One key…'))
    def undo_layout(self):
        if self.active!='control' or self.busy or not self.undo_plan:return
        from . import windows
        p=self.undo_plan;self.undo_plan=None;self.undo.hide();self.abort(True)
        if self.chosen()!=p.target:self.status(self.message('stale'));return
        self.run(lambda stop:windows.apply_placement(p,stop),
                  lambda _:self.status(self.t('Розмір відновлено.','Layout restored.')),self.t('Повертаю розмір…','Restoring size…'))
    def related(self):
        self.abort(True)
        try:
            names=recall(self.repo.list(),self.task.text())
            self.status(self.t('Пов’язані нотатки','Related notes'),', '.join(names) or self.t('Немає збігів.','No matches.'))
        except Exception:self.status(self.message('unsafe'))

    def vault(self):
        t=self.t
        q=self.page(t('Пам’ять','Memory'), t('Локальні нотатки Markdown. Для зв’язку введи [[Назва іншої нотатки]].',
                                       'Local Markdown notes. Use [[Another note]] to link ideas.'))
        self.current_note=None;self.changed=False;self.all_notes=[]
        self.folder=btn(t('Обрати папку Markdown','Choose Markdown folder'),self.choose_folder)
        self.owned=btn(t('Мої нотатки','My notes'),self.choose_owned)
        q.addLayout(row(self.folder,self.owned,None))
        filterbox=QLineEdit();self.filterbox=filterbox;filterbox.setPlaceholderText(t('Знайти нотатку…','Find a note…'))
        filterbox.textChanged.connect(self.search_notes)
        self.refreshbtn=btn(t('Оновити','Refresh'),self.refresh_notes)
        self.add_note=btn(t('+ Нова','+ New'),self.new_note,'primary')
        q.addLayout(row((filterbox,1),self.refreshbtn,self.add_note))
        self.stats=label('','quiet');q.addWidget(self.stats)
        bar=lay(None,False,12)
        self.names=QListWidget();self.names.setMinimumWidth(118);self.names.setMaximumWidth(215);self.names.setMaximumHeight(230)
        self.names.setAccessibleName(t('Нотатки','Notes'))
        self.names.itemClicked.connect(lambda i:self.load_note(i.text()))
        self.names.itemActivated.connect(lambda i:self.load_note(i.text()))
        self.graph=Graph();self.graph.motion=not self.reduced;self.graph.selected.connect(self.load_note);bar.addWidget(self.names,3);bar.addWidget(self.graph,7)
        q.addLayout(bar)
        editor=card(q,pad=16);self.name=QLineEdit()
        self.name.setMaxLength(64);self.name.setPlaceholderText(t('Назва нотатки','Note title'));editor.addWidget(self.name)
        self.note=QPlainTextEdit();self.note.setPlaceholderText(t('Збережи важливу деталь…','Capture something worth remembering…'))
        self.note.setMinimumHeight(100);self.note.setMaximumHeight(124);self.note.setTabChangesFocus(True)
        editor.addWidget(self.note);self.name.textEdited.connect(self.dirty);self.note.textChanged.connect(self.dirty)
        self.notestatus=label(t('Дані не надсилаються моделям.','No notes are sent to models.'),'quiet')
        self.savebtn=btn(t('Зберегти','Save'),self.save_note,'primary')
        editor.addLayout(row((self.notestatus,1),self.savebtn))
        self.details=label(t('Obsidian · відкрий папку як сховище після першого збереження.','Obsidian · open this folder as a vault after the first save.'),'quiet')
        self.location=label(str(self.repo.path),'quiet');self.location.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.location.hide()
        def locate():
            self.location.setVisible(self.location.isHidden())
            where.setText(t('Сховати шлях','Hide path') if not self.location.isHidden() else t('Шлях до папки','Folder path'))
            where.setAccessibleName(where.text())
        where=btn(t('Шлях до папки','Folder path'),locate,'link')
        q.addLayout(row((self.details,1),where));q.addWidget(self.location);q.addStretch()
    def vault_state(self):
        external=self.repo is not self.main_repo
        self.owned.setVisible(external);self.savebtn.setVisible(not external);self.add_note.setVisible(not external)
        self.name.setReadOnly(external or self.current_note is not None);self.note.setReadOnly(external)
        self.location.setText(str(self.repo.path))
        if external:
            self.details.setText(self.t('Лише перегляд · без підпапок та передавання в мережу.','Read only · no subfolders or uploads.'))
            self.notestatus.setText(self.t('Зовнішнє сховище, лише перегляд.','External folder, read only.'))
        else:self.details.setText(self.t('Obsidian · відкрий цю папку як сховище.','Obsidian · open this folder as a vault.'))
    def use_folder(self,repo):
        self.repo=repo;self.changed=False;self.current_note=None
        self.name.clear();self.note.clear();self.filterbox.clear();self.changed=False
        self.location.hide();self.vault_state();self.refresh_notes()
    def choose_owned(self):
        if self.discard():self.use_folder(self.main_repo)
    def choose_folder(self):
        if self.active!='memory' or not self.discard():return
        if not self.ask('Markdown',self.t('Прочитати лише файли .md у вибраній папці? До 180 нотаток, без підпапок, збереження чи передавання в мережу.',
            'Read only .md files in a folder you choose? Up to 180 notes, no subfolders, writes or uploads.')):return
        path=QFileDialog.getExistingDirectory(self,self.t('Вибери сховище','Choose folder'),'',QFileDialog.ShowDirsOnly|QFileDialog.DontResolveSymlinks)
        if not path or self.active!='memory':return
        try:self.use_folder(ReadOnlyFolder(path))
        except (ValueError,OSError):self.notestatus.setText(self.message('unsafe'))
    def dirty(self,*args):
        self.changed=True
        self.notestatus.setText(self.t('Не збережено.','Unsaved.'))
    def search_notes(self,*args):
        v=self.filterbox.text().strip().casefold()
        notes=[n for n in self.all_notes if v in (n.title+' '+n.content).casefold()]
        self.names.clear();self.names.addItems([n.title for n in notes])
        edges=links(notes)
        self.graph.set(notes,edges,self.current_note.title if self.current_note else '',self.dark)
        self.stats.setText((self.t('Нотатки: ','Notes: ')+str(len(notes))+self.t('   ·   Зв’язки: ','   ·   Links: ')+str(len(edges))+
                            (self.t('   ·   На графі показано 32','   ·   Showing 32 on graph') if len(notes)>32 else ''))
                           if self.all_notes else self.t('Створи першу нотатку. Граф з’явиться тут.','Create your first note to start the graph.'))
    def refresh_notes(self):
        try:self.all_notes=self.repo.list()
        except Exception:
            self.all_notes=[];self.notestatus.setText(self.message('unsafe'))
        self.search_notes()
    def discard(self):
        return not self.changed or self.ask(self.t('Незбережений текст','Unsaved text'),
                                     self.t('Відкинути незбережені зміни?','Discard unsaved changes?'))
    def new_note(self):
        if self.repo is not self.main_repo or not self.discard():return
        self.current_note=None;self.name.setReadOnly(False);self.name.clear();self.note.clear();self.changed=False
        self.name.setFocus();self.notestatus.setText(self.t('Нова нотатка','New note'));self.search_notes()
    def load_note(self,title):
        value=next((n for n in self.all_notes if n.title==title),None)
        if value is None or not self.discard():return
        self.current_note=value
        self.name.setText(value.title);self.name.setReadOnly(True)
        self.note.setPlainText(value.content.rstrip('\n'));self.changed=False
        self.notestatus.setText(self.t('Лише перегляд.','Read only.') if self.repo is not self.main_repo else self.t('Збережено локально.','Saved locally.'))
        self.graph.active=title;self.graph.update()
    def save_note(self):
        try:
            n=self.repo.save(self.name.text(),self.note.toPlainText(),self.current_note.rev if self.current_note else None)
            self.changed=False;self.filterbox.clear();self.current_note=n;self.refresh_notes();self.load_note(n.title)
        except Problem as exc:self.notestatus.setText(self.message(str(exc)))
        except (UnicodeError,OSError):self.notestatus.setText(self.message('unsafe'))
