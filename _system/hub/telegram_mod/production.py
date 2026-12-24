"""3-page native Telegram desk. Retains existing guarded NativeCore actions."""
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QWidget,QFrame,QHBoxLayout,QVBoxLayout,QBoxLayout,QSizePolicy,QAbstractButton
from .panel import Panel as NativeCore,COPY,ROUTES
from .panel_style import home_css,tokens,ACCENT_STOPS
from .desk import Drawer,EventRows,Mark,plain,Trace,chart_data

class Panel(NativeCore):
    def __init__(self,parent,data):
        super().__init__(parent,data)
        self.drawer=None;self.drawer_rows={};self.drawer_layouts=[];self.workgrids=[]
        self._inline_map=None;self._part="";self._appearance=None;self._signal=tokens("graphite");self._workspace_stamp=None;self._saved_settings_focus=None;self._drawer_notice=None;self.component=None

    def button(self,layout,a,b,fn,role="secondary",name=""):
        w=super().button(layout,a,b,fn,role,name)
        w.setMinimumWidth(0);w.setMinimumHeight(28)
        w.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
        w.setProperty("tgField",False);w.setProperty("tgAction",True)
        layout.setAlignment(w,Qt.AlignLeft)
        return w

    def feedback(self,msg):
        if self._drawer_notice is None:return super().feedback(msg)
        self._drawer_notice.setText(msg);self._drawer_notice.setAccessibleName(msg);self._drawer_notice.show()
        self.dynamic()

    def reflow(self):
        width=max(0,self.scroll.viewport().width())
        n=10 if width<430 else 16
        if hasattr(self,"canvas"):self.canvas.setContentsMargins(n,10,n,16)
        compact=width-2*n<700
        for row in self.responsive:
            row.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
        for row in self.drawer_layouts:
            row.setDirection(QBoxLayout.TopToBottom)
        for grid,value in self.workgrids:
            grid.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
            grid.setAlignment(Qt.AlignLeft|Qt.AlignTop)
            for i in range(grid.count()):grid.itemAt(i).widget().setMaximumWidth(16777215)
        if self.drawer is not None and self.drawer.geometry()!=self.rect():self.drawer.setGeometry(self.rect())

    def resizeEvent(self,event):
        super().resizeEvent(event)
        QTimer.singleShot(0,self,self.reflow)
    def hideEvent(self,event):
        self.close_drawer(restore=False)
        super().hideEvent(event)

    def close_drawer(self,*_,restore=True):
        drawer=self.drawer
        if drawer is None:return
        self.drawer=None;self.drawer_rows={};self.drawer_layouts=[];self._drawer_notice=None;self.component=None
        drawer.hide();drawer.deleteLater()
        self.scroll.setEnabled(True)
        focus=self._saved_settings_focus;self._saved_settings_focus=None
        if restore and focus:
            try:
                if focus.isVisible():focus.setFocus(Qt.OtherFocusReason)
            except RuntimeError:pass

    def open_tool(self,key):
        if self.drawer:return
        titles={
            "pair":("Підключення","Connection"),
            "credentials":("Ключі й облікові дані","Keys and credentials"),
            "rules":("Правила обговорення","Discussion rules"),
            "journal":("Журнал перевірок","Moderation journal"),
            "lab":("Перевірка моделей","Model testing"),
            "demo":("Локальний приклад","Local example")
        }
        if key not in titles:return
        self._saved_settings_focus=self.window().focusWidget()
        drawer=Drawer(self,self.t(*titles[key]),self.t("Чат-бот Telegram","Telegram Chatbot"),
                      self.t("Закрити панель","Close panel"),self.state[-1] is True)
        old_body,old_rows,old_responsive=self.body,self.rows,self.responsive
        self.body,self.rows,self.responsive=drawer.body,{},[]
        try:
            if key=="pair":
                super().overview() # Existing pairing/start/stop/delete/forget callbacks, unchanged.
                guide=self.button(drawer.body,"Майстер підключення","Setup progress",lambda:self.open_component("setup"),"link","tgGuide")
                drawer.body.removeWidget(guide);drawer.body.insertWidget(1,guide,0,Qt.AlignLeft)
            elif key=="credentials":super().connections()
            elif key=="rules":super().policy()
            elif key=="lab":super().lab()
            elif key=="demo":
                from .component_view import ComponentView
                self.component=ComponentView(drawer,"demo",(),self.en,self.state[2],self.state[3])
                drawer.body.addWidget(self.component)
            else:self.journal_card(self.body,full=True)
            drawer.body.addStretch()
            self._drawer_notice=self.text("","","muted",drawer.body);self._drawer_notice.hide()
            self.drawer_rows,self.drawer_layouts=self.rows,self.responsive
        except Exception:
            self._drawer_notice=None
            drawer.deleteLater()
            raise
        finally:
            self.body,self.rows,self.responsive=old_body,old_rows,old_responsive
        self.drawer=drawer
        drawer.dismiss.connect(self.close_drawer)
        self.scroll.setEnabled(False)
        drawer.setGeometry(self.rect());drawer.show();drawer.raise_();self.reflow();drawer.motion()
        self.dynamic(initial=True)

    def open_component(self,key):
        if key=="demo":return self.open_tool("demo")
        if key!="setup" or self.drawer is None:return
        if self.component is not None:return
        from .component_view import ComponentView
        d=self.svc.info()
        self.component=ComponentView(self.drawer,"setup",self.connection_steps(d),self.en,self.state[2],self.state[3])
        self.drawer.body.insertWidget(2,self.component)

    @staticmethod
    def connection_steps(d):
        return bool(d["owner"] and d["token"]),bool(d["pair"] or d["groups"]),bool(d["groups"])
    def present(self,kind,en,theme,reduced,accent="blue",forced=False):
        if kind not in ROUTES:return
        accent=accent if isinstance(accent,str) and accent in ACCENT_STOPS else "blue"
        spec=(theme,accent,forced is True)
        dirty=spec!=self._appearance
        if dirty:self._appearance=spec;self._signal=tokens(*spec)
        old=self.state
        self.state=(kind,en,theme,reduced)
        if old and old[:2]==self.state[:2]:
            if dirty:
                self.setStyleSheet(home_css(*spec))
                if "trace" in self.rows:self.rows["trace"].update()
            return
        self.close_drawer(restore=False)
        self._anchors={};self.component=None;self._inline_guide=None
        self._part="";self._inline_map=None
        self.en=en;self.rows={};self.responsive=[];self.workgrids=[];self.notice.hide()
        removed=self.scroll.takeWidget()
        if removed:removed.deleteLater()
        root=QWidget();root.setObjectName("tgCanvas")
        self.canvas=QVBoxLayout(root);self.canvas.setSpacing(0);self.canvas.setAlignment(Qt.AlignTop)
        wrap=QWidget();wrap.setObjectName("tgContent");wrap.setMaximumWidth(1010)
        wrap.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Minimum)
        layout=QVBoxLayout(wrap);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        self.canvas.addWidget(wrap,0);self.scroll.setWidget(root)
        section,_=ROUTES[kind];self.detail=section
        self.head=QWidget();self.head.setObjectName("tgDeskHead")
        hdr=QVBoxLayout(self.head);hdr.setContentsMargins(0,0,0,0);hdr.setSpacing(4)
        self.text(*{"overview":("Чат-бот Telegram","Telegram chatbot"),"settings":("Налаштування бота","Bot settings"),"moderation":("Модерація","Moderation")}[section],"headline",hdr)
        self.text(*{"overview":("Один канал, його група обговорень та останні події бота.","One channel, its discussion group, and the bot’s recent activity."),
                    "moderation":("Керуйте правилами групи й переглядайте дії бота.","Manage discussion rules and review bot actions."),
                    "settings":("Підключення, локальні ключі та моделі для перевірки.","Connections, local credentials and moderation models.")}[section],"intro",hdr)
        layout.addWidget(self.head);layout.addSpacing(16)
        page=QWidget();page.setObjectName("tgDeskBody")
        self.body=QVBoxLayout(page);self.body.setContentsMargins(0,0,0,0);self.body.setSpacing(0)
        layout.addWidget(page)
        getattr(self,{"overview":"render_overview","moderation":"render_moderation","settings":"render_settings"}[section])()
        self.setStyleSheet(home_css(*spec));self.scroll.verticalScrollBar().setValue(0)
        self.reflow();self.dynamic(initial=True)
        # Old bookmarks scroll to the real inline form; they never open an inner tab or drawer.
        anchor={"rules":"Discussion policy","lab":"Model test","journal":"journal"}.get(kind)
        if anchor and anchor in self._anchors:
            captured=self.state
            QTimer.singleShot(0,self,lambda:self.scroll.ensureWidgetVisible(self._anchors[anchor],0,12) if self.state==captured else None)

    def route_targets(self,whole=True):
        from route_motion import layout_nodes
        groups=[]
        for node in layout_nodes(self.body):
            if node.layout() is not None and node.property("tgRole") is None:groups.extend(layout_nodes(node.layout()))
            else:groups.append(node)
        return ([self.head] if whole else [])+sorted(groups,key=lambda w:(w.mapTo(self,w.rect().topLeft()).y(),w.mapTo(self,w.rect().topLeft()).x()))

    def work(self):
        grid=QBoxLayout(QBoxLayout.LeftToRight);grid.setContentsMargins(0,0,0,0);grid.setSpacing(16)
        cols=[]
        for ratio in (7,5):
            widget=QWidget();widget.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Minimum);widget.setMinimumWidth(0)
            stack=QVBoxLayout(widget);stack.setContentsMargins(0,0,0,0);stack.setSpacing(8);stack.setAlignment(Qt.AlignTop)
            grid.addWidget(widget,ratio);cols.append(stack)
        self.body.addLayout(grid)
        self.workgrids.append((grid,grid.itemAt(1).widget()))
        return tuple(cols)

    def surface(self,layout,role="surface",pad=(10,8,10,8),gap=6):
        frame=QFrame();frame.setProperty("tgRole",role)
        g=QVBoxLayout(frame);g.setContentsMargins(*pad);g.setSpacing(gap);layout.addWidget(frame)
        return g

    def line(self,layout,icon,a,b,caption=("", "")):
        r=QHBoxLayout();r.setContentsMargins(0,0,0,0);r.setSpacing(8)
        r.addWidget(Mark(icon),0)
        col=QVBoxLayout();col.setContentsMargins(0,0,0,0);col.setSpacing(2);r.addLayout(col,1)
        label=self.text(a,b,"entry",col)
        tail=self.text(*caption,"caption",col)
        tail.setVisible(bool(caption[0] or caption[1]))
        layout.addLayout(r)
        return label,tail,r

    def journal_card(self,layout,full=False):
        area=self.surface(layout,"homeList",(6,6,6,6),0)
        self._anchors["journal"]=area.parentWidget()
        heading=QHBoxLayout();heading.setContentsMargins(10,4,6,4);heading.setSpacing(6)
        label=plain(self.t("Журнал перевірок","Moderation journal") if full or self.detail!="overview"
                    else self.t("Останні події","Recent events"),"group",True)
        heading.addWidget(label,1)
        if not full:
            def expand():
                rows.limit=3 if rows.limit==100 else 100
                btn.setText(self.t("Згорнути","Show less") if rows.limit==100 else self.t("Усі події","All events"))
                btn.setAccessibleName(btn.text());self.dynamic(True)
            btn=self.button(heading,"Усі події","All events",expand,"link","tgJournal")
        area.addLayout(heading)
        rows=EventRows(self.t,100 if full else (3 if self.detail=="overview" else 8))
        area.addWidget(rows);self.rows["recent"]=rows
        self.text("Без тексту, імен та ID. Журнал очищається із закриттям Hub.",
                  "No message text, names or IDs. The journal clears when Hub closes.","caption",layout)

    def _signal_text(self,layout,key,a,b,role):
        w=self.text(a,b,role,layout);self.rows[key]=w;return w

    def group(self,a,b,desc=None,surface=False):
        if not self._inline_map:return super().group(a,b,desc,surface)
        target=self._inline_map.get(b,self._inline_map["*"])
        g=self.surface(target,"homeList",(12,10,12,12),7)
        self._anchors[b]=g.parentWidget()
        self.text(a,b,"group",g)
        if desc:self.text(*desc,"muted",g)
        return g
    def separator(self,layout):
        if self._inline_map and layout is self.body:return
        return super().separator(layout)
    def _forms(self,method,placements):
        self._inline_map=placements
        try:method()
        finally:self._inline_map=None
    def _summary(self,col,title,rows):
        g=self.surface(col,"homeList",(12,10,12,10),6)
        self.text(*title,"group",g)
        for key,a,b in rows:
            self.separator(g)
            l=QHBoxLayout();l.setSpacing(8);g.addLayout(l)
            name=self.text(a,b,"caption",l);l.setStretchFactor(name,1);w=plain("","entry",True)
            w.setAlignment(Qt.AlignRight|Qt.AlignVCenter);l.addWidget(w,1);self.rows[key]=w
        return g

    def label_input(self,layout,w,a,b):
        w=super().label_input(layout,w,a,b)
        w.setMinimumHeight(31);w.setMaximumWidth(360);return w

    def combo(self,layout,a,b):
        from PySide6.QtWidgets import QListView,QAbstractItemView,QStyledItemDelegate
        from PySide6.QtCore import QSize
        w=super().combo(layout,a,b);w.setMinimumHeight(28);w.setMaximumWidth(300)
        view=QListView(w);view.setUniformItemSizes(True);view.setSpacing(1)
        view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        w.setView(view);view.setItemDelegate(QStyledItemDelegate(view))
        return w

    def render_overview(self):
        left,right=self.work()
        self._forms(super().overview,{"*":left,"Verified discussion":right})
        # Only the optional, read-only illustrated guide/demo leaves this page.
        # Pairing and admin actions themselves are inline, backed by the original guarded callbacks.
        g=self.surface(right,"homeList",(12,10,12,12),5)
        self.text("За останню годину","Last hour","group",g)
        trace=Trace(self);trace.setMaximumHeight(64);g.addWidget(trace);self.rows["trace"]=trace
        self._signal_text(g,"traceCaption","","","caption")
        row=self.row(g,False)
        for k,uk,en in (("checked","Перевірено","Reviewed"),("removed","Видалено","Deleted"),("review","На розгляд","For review")):
            sub=self.stack(row);self._signal_text(sub,k,"0","0","metric");self.text(uk,en,"caption",sub)
        self.text("Підсумок останніх 100 записів.","Totals for the last 100 events.","caption",g)
        self.journal_card(right)
        more=self.row(right)
        self.button(more,"Стан підключення","Setup progress",lambda:self._guide_in_place(right),"link","tgGuide")
        self.button(more,"Локальна проба","Local demo",lambda:self.open_component("demo"),"link","tgOfflineDemo")

    def _guide_in_place(self,layout):
        if self._inline_guide is not None:return
        from .component_view import ComponentView
        self._inline_guide=ComponentView(self,"setup",self.connection_steps(self.svc.info()),self.en,self.state[2],self.state[3])
        layout.addWidget(self._inline_guide)

    def render_moderation(self):
        left,right=self.work()
        self._forms(super().policy,{"*":left,"Exceptions":right})
        self.journal_card(right,full=True)

    def render_settings(self):
        left,right=self.work()
        self._forms(super().connections,{"*":left})
        self._forms(super().lab,{"*":right,"Model test":right})

    def _text(self,key,value):
        label=self.rows.get(key)
        if label:
            if label.text()!=value:label.setText(value)
            label.setVisible(bool(value))

    def dynamic(self,initial=False):
        if not self.isVisible() and not initial:return
        d=self.svc.info();rs=self.rows
        working=d["status"] in {"running","starting"};has_creds=bool(d["owner"] and d["token"])
        ready=bool(d["groups"]);pair=bool(d["pair"]);can_start=not working and bool(ready or pair)
        labels={k:self.t(*v) for k,v in COPY.items()}
        self._text("runStatus",self.t("Спостереження зупинено","Monitoring is stopped") if not working else self.t("Захист обговорення активний","Discussion protection active") if d["status"]=="running" else self.t("Підключення бота","Connecting the bot"))
        self._text("runCaption",self.t("Не читає й не видаляє коментарі.","Not reading or deleting comments.") if not working else
                   self.t("Один канал і його група обговорень.","One channel and its discussion group."))
        self._text("pairCaption",self.t("Групу перевірено","Discussion verified") if ready else
                   self.t("Очікує підтвердження","Awaiting verification") if pair else
                   self.t("Ще не підключено","Not connected yet"))
        armed=bool(d["armed"])
        processing=working and ready and bool(d["policies"])
        self._text("modeStatus",self.local("armed" if armed else "review-mode"))
        self._text("modeCaption",self.t("Обробку не запущено.","Processing is not running.") if not processing else
                   self.t("Діє лише для учасників, які дали згоду.","Active only for members who opted in."))
        policies=[v for v in d["policies"].values() if isinstance(v,dict)]
        active=next((v.get("model") for v in policies if v.get("model") in {"gemini-decision-1","gemini-decision-2"}),None)
        self._text("currentModel",active.replace("gemini-decision-","Gemini Decision ") if active else "Gemini Decision")
        for k,allowed in (("runSetup",not has_creds),("runStart",can_start),("runStop",working)):
            button=rs.get(k)
            if button:button.setVisible(allowed);button.setEnabled(allowed)
        if "trace" in rs:
            buckets,counts=chart_data(d.get("events",()),self.svc.now())
            rs["trace"].set_values(buckets)
            self._text("traceCaption",self.t("Остання година · крок 5 хв","Last hour · 5 min intervals") if any(buckets) else self.t("За останню годину перевірок не було","No checks in the last hour"))
            for k,v in zip(("checked","removed","review"),counts):self._text(k,str(v))
            rs["trace"].setAccessibleName(self.t("Перевірок за останню годину: ","Checks in the last hour: ")+str(sum(buckets)))
            self._text("runBadge",self.local(d["status"]) if d["status"] in COPY else self.t("Недоступний","Unavailable"))
            badge=rs.get("runBadge")
            if badge and badge.property("activeFlag")!=working:
                badge.setProperty("activeFlag",working);badge.style().unpolish(badge);badge.style().polish(badge)
        for k in ("owner","token","google","nvidia"):
            self._text("saved_"+k,self.t("Збережено","Saved") if d.get(k) else self.t("Не додано","Not set"))
        if "enable" in rs or "status" in rs:NativeCore.dynamic(self,initial)
        if "recent" in rs:rs["recent"].update_events(d["events"],labels)
        if self.component is not None and self.component.kind=="setup":self.component.set_steps(self.connection_steps(d))
        if getattr(self,"_inline_guide",None) is not None:self._inline_guide.set_steps(self.connection_steps(d))
        if self.drawer:
            self.rows=self.drawer_rows
            try:
                if "recent" in self.rows:self.rows["recent"].update_events(d["events"],labels)
                else:super().dynamic(initial)
            finally:self.rows=rs

    def dispose(self):
        self.close_drawer(restore=False);super().dispose()
