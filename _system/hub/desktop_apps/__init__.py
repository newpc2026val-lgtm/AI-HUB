"""Native temperature windows; the web bridge supplies layout only."""
from __future__ import annotations
import json
import time
from PySide6.QtCore import QObject, QPoint, QRect, Qt, Slot, QTimer, QEvent, QVariantAnimation, QEasingCurve
from PySide6.QtWebEngineCore import QWebEngineScript
from PySide6.QtWidgets import QApplication
from .thermal_geometry import WidthMotion, work_area, near_edge
from .native_thermal_attempt import available as thermal_attempt_available

TRANSPORT = r"""
window.hubDesktopLayout = relay => {
 const root=document.documentElement, motion=matchMedia("(prefers-reduced-motion: reduce)");
 const fixedScope=()=>location.origin.startsWith("http://127.0.0.1:")&&location.pathname==="/ui/"&&window.top===window;
 let navNode=null, navClip=null, navSurface=null, navPointer=0;
 const routeInScope=()=>["","#/","#/desktop/thermal","#/desktop/thermal/settings"].includes(location.hash);
 const railInMotion=()=>{
   if(root.classList.contains("hub-arrive")&&!root.classList.contains("hub-home-return")&&
      !root.classList.contains("hub-still")&&!motion.matches)return true;
   const rail=document.querySelector(".app > .side");
   return !!rail?.getAnimations({subtree:true}).some(a=>a.animationName==="hubRailIn"&&(a.pending||a.playState==="running"));
 };
 function slotGuard(){
   if(!fixedScope()||document.visibilityState!=="visible"||railInMotion())return [];
   const side=document.querySelector(".app > .side");
   const rail=side?.querySelector(".side-scroll.hub-nav-scroll");
   const menu=rail?.querySelector("nav.hub-nav");
   const row=menu?.querySelector(':scope > [data-list="sidebar"][data-row="/desktop/thermal"][data-thermal-nav]');
   if(row!==navNode||rail!==navClip||side!==navSurface){
     navResize.disconnect();navNode=row;navClip=rail;navSurface=side;
     for(const x of [row,rail,side])if(x)navResize.observe(x);
   }
   if(!row||!rail||!side||side.hasAttribute("data-reordering")||side.querySelector(".hub-carry")||navPointer>0||
      row.closest(".hub-carry,[data-drag]"))return [];
   const order=[...menu.children].filter(x=>x.dataset.list==="sidebar"&&x.dataset.row),ix=order.indexOf(row);
   if(ix<0||order.length>20)return [];
   if(order.some(el=>el.getAnimations().some(x=>x.playState==="running"&&x.effect?.getKeyframes().some(k=>String(k.transform||"").startsWith("translateY("))))){queue();return [];}

   const r=row.getBoundingClientRect(), c=rail.getBoundingClientRect(), sb=side.getBoundingClientRect();
   const grip=row.querySelector(":scope > .hub-grip")?.getBoundingClientRect();
   if(!grip||grip.width<12||grip.left<=r.left+44||grip.left>r.right||
      r.top<c.top-.5||r.bottom>c.bottom+.5||Math.abs(sb.left)>.5||r.left<c.left-.5||r.right>c.right+.5)return [];
   const w=grip.left-r.left-1;
   for(const [dx,dy] of [[.5,.5],[.18,.25],[.82,.75]]){
     const hit=document.elementFromPoint(r.left+w*dx,r.top+r.height*dy);
     if(!row.contains(hit))return [];
   }
   if(order.some(other=>other!==row&&(()=>{
      const b=other.getBoundingClientRect();
      return b.top<r.bottom-.5&&b.bottom>r.top+.5&&b.left<r.left+w&&b.right>r.left;
   })()))return [];
   return [r.left,r.top,w,r.height,c.top,c.bottom,sb.right,innerWidth,innerHeight,ix,order.length].map(v=>Math.round(v*8)/8);
 }
 function toggleSlotGuard(parent){
   if(parent.length!==11)return [];
   const arrow=navNode?.querySelector(':scope > button[data-thermal-toggle]');
   const grip=navNode?.querySelector(':scope > .hub-grip')?.getBoundingClientRect();
   if(!arrow||!grip||arrow.hidden||arrow.disabled)return [];
   const a=arrow.getBoundingClientRect(), r=navNode.getBoundingClientRect();
   if(a.width<18||a.width>29||a.height<21||a.height>r.height+.25||
      a.top<r.top-.25||a.bottom>r.bottom+.25||a.left<grip.right||a.right>r.right+.25||
      ![[.22,.26],[.5,.5],[.78,.74]].every(([x,y])=>arrow.contains(document.elementFromPoint(a.left+a.width*x,a.top+a.height*y))))return [];
   return [a.left,a.top,a.width,a.height,...parent.slice(4)].map(v=>Math.round(v*8)/8);
 }
 function subSlotGuard(parent){
   if(parent.length!==11||!routeInScope())return [];
   const wrap=navNode?.nextElementSibling;
   if(wrap?.id!=="thermal-children"||!wrap.classList.contains("expanded"))return [];
   const children=[...wrap.querySelectorAll(".me-list > button[data-thermal-action]")];
   if(children.length!==2||children[0].dataset.thermalAction!=="readings"||children[1].dataset.thermalAction!=="settings")return [];
   const c=navClip.getBoundingClientRect(), rail=navSurface.getBoundingClientRect();
   let last=parent[1]+parent[3];
   return children.map((el,i)=>{
     const r=el.getBoundingClientRect(), prior=last;
     last=r.bottom;
     if(r.top<prior-.5||r.top>prior+22||r.left<c.left-.5||r.right>c.right+.5||
        r.top<c.top-.5||r.bottom>c.bottom+.5||r.height<28||r.height>38||
        ![[.18,.24],[.5,.5],[.82,.76]].every(([x,y])=>el.contains(document.elementFromPoint(r.left+r.width*x,r.top+r.height*y))))return [];
     return [r.left,r.top,r.width,r.height,c.top,c.bottom,rail.right,innerWidth,innerHeight,i,2].map(v=>Math.round(v*8)/8);
   });
 }
 const navResize=new ResizeObserver(queue);
 addEventListener("pointerdown",e=>{if(e.target?.closest?.(".hub-grip")){navPointer=Number(e.pointerId)||1;queue()}},true);
 for(const name of ["pointerup","pointercancel","blur"])addEventListener(name,()=>{navPointer=0;queue()},true);
 for(const name of ["scroll","transitionstart","transitionend","animationend","focus","blur","visibilitychange"])addEventListener(name,queue,true);

 let sentTheme="";
 function appearance(){
   if(!fixedScope())return;
   const mode=root.dataset.themeMode,resolved=root.dataset.theme;
   if(!mode||!resolved||sentTheme===mode+":"+resolved)return;
   sentTheme=mode+":"+resolved;
   relay.presentTheme(mode,resolved);
 }
 new MutationObserver(appearance).observe(root,{attributes:true,attributeFilter:["data-theme","data-theme-mode"]});
 appearance();
 root.dataset.desktopThermal="1";
 let slot=null, queued=false, prev="";
 const resize=new ResizeObserver(queue);
 // Invalidate owned rectangles in the same render notification, without
 // waiting for RAF or the geometry's normal settle timer.
 function revokeMovingRail(){
   if(fixedScope()&&railInMotion()){
     const revoked='{"nativeRailMoving":true}';
     if(prev!==revoked){prev=revoked;relay.layout(revoked)}
   }
   queue();
 }
 new MutationObserver(revokeMovingRail).observe(root,{attributes:true,attributeFilter:["class"]});
 for(const name of ["animationstart","animationcancel","animationend"]){
   addEventListener(name,e=>{if(e.animationName==="hubRailIn")revokeMovingRail()},true);
 }
 if(railInMotion())revokeMovingRail();
 function queue(){if(!queued){queued=true;requestAnimationFrame(layout)}}
 function layout(){
   queued=false;
   const el=location.hash==="#/desktop/thermal"?document.querySelector("main > [data-desktop-pane]"):null;
   const rail=document.querySelector(".app");
   if(el!==slot){resize.disconnect();slot=el;if(slot)resize.observe(slot);if(rail)resize.observe(rail)}
   const box=slot?.getBoundingClientRect();
   const moving=railInMotion();
   const nav=moving?[]:slotGuard();
   const packet=JSON.stringify({
     pane:slot?.dataset.desktopPane||"", lang:slot?.dataset.desktopLang||root.lang,
     theme:root.dataset.theme, reduced:motion.matches,
     sideEdge:slot && !rail?.querySelector(".side[data-reordering]") ? rail?.querySelector(":scope > .side")?.getBoundingClientRect().right : null,
     rect:box?[box.x,box.y,box.width,box.height,innerWidth,innerHeight]:[],
     collapsed:!!rail?.classList.contains("collapsed"), nativeRailMoving:moving,
     nav, navToggle:toggleSlotGuard(nav), childNav:subSlotGuard(nav),
     thermalSettings:location.hash==="#/desktop/thermal/settings"&&!!document.querySelector("main > [data-thermal-settings]"),
     covered:[...document.querySelectorAll(".overlay,dialog[open],.menu,.pop")].some(n=>
       n.getClientRects().length&&getComputedStyle(n).visibility!=="hidden")
   });
   if(packet!==prev)relay.layout(packet);
   prev=packet;
 }
 new MutationObserver(queue)
    .observe(root,{subtree:true,childList:true,attributes:true,
      attributeFilter:["class","data-desktop-pane","data-desktop-lang","open","data-reordering","data-drag","data-row"]});
 new MutationObserver(queue).observe(root,{attributes:true,attributeFilter:["lang","data-theme"]});
 addEventListener("desktop-refresh-layout",()=>{prev="";queue()});
 for(const name of ["resize","hashchange","pageshow"])addEventListener(name,queue);
 motion.addEventListener("change",queue);
 queue();
};
"""

class Relay(QObject):
    def __init__(self,owner):
        super().__init__(owner)
        self.owner=owner
    @Slot(str,str)
    def presentTheme(self,mode,resolved):
        """Presentation only. It cannot change configuration or grant access."""
        owner=self.owner
        if not owner.closing and owner.host._local(owner.page.url()):
            update=getattr(owner.window,"preview_chrome_theme",None)
            if update:update(mode,resolved)

    @Slot(str)
    def layout(self,raw):
        if self.owner.closing or len(raw)>1024:return
        try:
            data=json.loads(raw)
            if isinstance(data,dict):self.owner.layout(data)
        except Exception as e:
            self.owner.hide_embedded()
            self.owner.status("error")
            self.owner.window.hub.log.add("warning","Desktop panel: "+type(e).__name__,"warn")


class DesktopPortal(QObject):
    """One host surface and two movable panels (possibly joined). No route can launch a process."""
    def __init__(self,window,host):
        super().__init__(window)
        self.window,self.host,self.page=window,host,host.page
        self.frames={}
        self.monitor=None
        self.closing=self.reduced=self.dark=False
        self.lang="uk"
        self.bounds=QRect()
        self.active=self.state=self.presentation=None
        self.covered=False
        self.collapsed=False
        self.side_edge=None
        self.theme="light"
        self._drag_target=None
        self._dock_cue=None
        self._retiring=[]
        self._redocking=False
        self._finish_generation=0
        self._width=WidthMotion(self)
        self.live=(not window._smoke and QApplication.platformName().lower()=="windows")
        self.nav=None
        self.nav_children={}
        self.native_slot="main"
        self.thermal_settings_visible=False
        self.native_deadline=0.0
        self.native_generation=None
        self.native_timer=QTimer(self)
        self.native_timer.setInterval(75)
        self.native_timer.timeout.connect(self._consume_local_temperature)
        if self.live:
            try:
                from .native_thermal_nav import NativeThermalNav
                self.nav=NativeThermalNav(self)
                self.nav_children={k:NativeThermalNav(self,k) for k in ("toggle","readings","settings")}
                self.page.loadFinished.connect(lambda ok:self._sync_nav_controls() if ok else None)
            except (OSError,AttributeError,RuntimeError):
                # Portable fallbacks still show thermal data, never elevate from a web trigger.
                self.nav=None
        self.relay=Relay(self)
        host.channel.registerObject("desktop",self.relay)
        script=QWebEngineScript()
        script.setName("Rebuilt · Desktop panels")
        script.setWorldId(QWebEngineScript.ScriptWorldId.ApplicationWorld)
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setRunsOnSubFrames(False)
        source="if(location.origin==='http://127.0.0.1:%d'&&location.pathname==='/ui/')" % host.port
        script.setSourceCode(source+"{\n"+TRANSPORT+"\n}")
        self.page.scripts().insert(script)
        self.page.urlChanged.connect(self.route)
        self.page.loadStarted.connect(self.hide_embedded)
        self.page.loadStarted.connect(self._pause_native_navigation)
        self.window.installEventFilter(self)
        if self.live:QTimer.singleShot(550,self.warm)

    def eventFilter(self,obj,event):
        if not self.closing and event.type()==QEvent.Type.Resize and self._dock_cue is not None:
            self._dock_cue.follow()
        return False

    def warm(self):
        if self.closing:return
        if not self.monitor:
            from .panels import Monitor
            self.monitor=Monitor(self)
        self.monitor.wake()
        # Read-only preflight in a separate worker: no driver load, no UAC.
        if self.live and self.monitor.source_state is None:self.monitor.check_cpu_source()

    def text(self,uk,en):
        return en if self.lang=="en" else uk

    def current(self):
        url=self.page.url()
        if not self.host._local(url):return None
        return "thermal" if url.fragment()=="/desktop/thermal" else None

    def _native_destination(self):
        url=self.page.url()
        if not self.host._local(url):return ""
        path=url.fragment()
        if path=="/desktop/thermal":return "readings"
        if path=="/desktop/thermal/settings":return "settings"
        return ""

    def _native_child_scope(self):
        url=self.page.url()
        return self.host._local(url) and url.fragment() in ("","/","/desktop/thermal","/desktop/thermal/settings")

    def _sync_nav_controls(self):
        if self.nav:self.nav.sync()
        for gate in self.nav_children.values():gate.sync()

    def route(self,*_):
        if self.closing:return
        from route_motion import reset_route
        reset_route(self.frames.get("thermal"))
        self.thermal_settings_visible=False
        self.hide_embedded()
        if self.native_deadline and (self.native_slot=="toggle" or self._native_destination()!=self._click_destination(self.native_slot)):
            self.clear_native_gesture()
        self.state=None
        self.clear_target()
        self._finish_generation+=1
        if self.nav:self.nav.redraw()
        if self.current():
            self.presentation=None
            self.host._evaluate("delete document.documentElement.dataset.thermalUnfold;window.dispatchEvent(new Event('desktop-refresh-layout'))")
        else:
            self.leave_thermal()
            self.host._evaluate("delete document.documentElement.dataset.desktopState")

    def leave_thermal(self):
        if self.presentation=="leaving":return
        w=self.window
        if (self._width.original is not None and w.width()!=self._width.original and
            not any((self.reduced,w.isMaximized(),w.isMinimized(),w.isFullScreen()))):
            self.presentation="leaving"
            side=64 if self.collapsed else 210
            self.host._evaluate("document.documentElement.style.setProperty('--thermal-leave-rail',"+
                                json.dumps(str(side)+'px')+");document.documentElement.dataset.thermalLayout='leaving'")
            self._width.set_target(2,side)
        else:
            self.geometry_mode(2)

    def width_settled(self):
        if self.closing or self.presentation!="leaving" or self.current():return
        self.presentation="full"
        if self.nav:self.nav.sync()
        generation=self._finish_generation
        self.host._evaluate("document.documentElement.dataset.thermalLayout='full';document.documentElement.dataset.thermalUnfold='1'")
        def done():
            if not self.closing and generation==self._finish_generation:
                self.host._evaluate("delete document.documentElement.dataset.thermalUnfold")
        QTimer.singleShot(294,done)

    def _pause_native_navigation(self):
        self.native_deadline=0.0
        self.native_timer.stop()
        self.thermal_settings_visible=False
        if self.nav:self.nav.offer_slot([])
        for gate in self.nav_children.values():gate.offer_slot([])

    def _queue_thermal_note(self,state):
        if self.monitor and (not self.monitor.consent_state or self.monitor.can_request_sensor()):
            self.monitor.intent_note=state
            for frame in self.monitor.visible():frame.redraw()

    def clear_native_gesture(self):
        self.native_deadline=0.0
        self.native_generation=None
        self.native_timer.stop()

    def clear_main_native_gesture(self):
        if self.native_slot=="main":self.clear_native_gesture()

    def clear_child_native_gesture(self,kind):
        if self.native_slot==kind:self.clear_native_gesture()

    @staticmethod
    def _click_destination(kind):
        return "settings" if kind=="settings" else "readings"

    def _thermal_destination_ready(self,kind):
        if kind=="toggle":
            # The arrow opens a menu, not another page. Only its own bounded,
            # visible native receipt in the current Hub page can proceed.
            return self.host._local(self.page.url())
        if self._native_destination()!=self._click_destination(kind):return False
        return self.thermal_settings_visible if kind=="settings" else self.active=="thermal"

    def activate_thermal_child(self,verified,generation,kind):
        """Only a native child receipt can start the existing one-shot consent."""
        if kind not in ("readings","settings"):return
        self.activate_thermal_native(verified,generation,kind)

    def activate_thermal_native(self,verified,generation=None,kind="main"):
        """Called by the fixed native control only. Not a Slot, RPC, URI or browser action."""
        if kind not in ("main","toggle","readings","settings"):return
        gate=self.nav if kind=="main" else self.nav_children.get(kind)
        if self.closing or not self.live or not gate or not gate.shown or self.covered:return
        if kind=="toggle" and not self._thermal_destination_ready(kind):return
        if kind in ("readings","settings") and not self._native_child_scope():return
        if verified is True and gate.authoritative(generation):
            from .sensor_consent import foreground
            if foreground(gate.host_hwnd):
                if (thermal_attempt_available() and not self.native_deadline and
                        (not self.monitor or self.monitor.can_request_sensor())):
                    self.native_deadline=time.monotonic()+3.2
                    self.native_generation=generation
                    self.native_slot=kind
                    self.native_timer.start()
                    self._queue_thermal_note("connecting")
        elif kind!="toggle":
            self._queue_thermal_note("unverified")
        if kind=="toggle":
            if self.host._local(self.page.url()):
                self.host._evaluate("window.dispatchEvent(new Event('hub-thermal-branch-toggle'))")
            return
        if kind=="main":
            if self.current()!="thermal":self.navigate()
        else:
            dest=self._click_destination(kind)
            if self._native_destination()!=dest:
                if dest=="readings":self.navigate()
                else:self.host._evaluate("location.hash='#/desktop/thermal/settings'")

    def _consume_local_temperature(self):
        if not thermal_attempt_available():
            if self.native_deadline:self.clear_native_gesture()
            return
        if self.closing or not self.native_deadline or self.covered or time.monotonic()>=self.native_deadline:
            if self.native_deadline and not self.closing:self._queue_thermal_note("expired")
            self.native_deadline=0.0
            self.native_timer.stop()
            return
        kind=getattr(self,"native_slot","main")
        if kind=="main":
            if self.current()!="thermal" or self.active!="thermal":return
        elif not self._thermal_destination_ready(kind):return
        from .sensor_consent import foreground
        gate=self.nav if kind=="main" else self.nav_children.get(kind)
        if (not gate or not gate.authoritative(self.native_generation) or not foreground(gate.host_hwnd)):
            self._queue_thermal_note("unverified")
            self.native_deadline=0.0
            self.native_timer.stop()
            return
        monitor=self.monitor
        if not monitor or not monitor.polled:return
        from .thermal_preferences import thermal_cpu_source
        if thermal_cpu_source(self)=="coretemp":
            self.clear_native_gesture()
            self._queue_thermal_note(None)
            return
        cpu=monitor.stats.get(monitor.selected["cpu"])
        if not cpu or not cpu.latest or not cpu.valid:return
        if cpu.latest.temp is not None or not cpu.latest.values.get("amd") or "ryzen" not in cpu.latest.name.lower():
            self._queue_thermal_note(None)
            self.native_deadline=0.0
            self.native_timer.stop()
            return
        state=monitor.source_state
        if state is None:
            monitor.check_cpu_source()
            return
        if state=="checking":return
        # Consume before any worker starts; route updates cannot re-use this ticket.
        valid_until=self.native_deadline
        generation=self.native_generation
        self.clear_native_gesture()
        if state in ("registered","absent") and monitor.reviewed_source and monitor.can_request_sensor():
            accepted=(monitor._request_sensor_from_native(valid_until,generation) if kind=="main" else
                      monitor._request_sensor_from_native(valid_until,generation,kind))
            if not accepted:self._queue_thermal_note("expired")
        else:self._queue_thermal_note(None)

    def hide_embedded(self):
        frame=self.frames.get("thermal")
        if frame:frame.hide()
        self.active=None
        self.bounds=QRect()

    def status(self,value):
        if value!=self.state:
            self.state=value
            self.host._evaluate("document.documentElement.dataset.desktopState="+json.dumps(value))

    def geometry_mode(self,count):
        mode={2:"full",1:"solo",0:"rail"}[count]
        if self.presentation!=mode:
            self.presentation=mode
            self.host._evaluate("document.documentElement.dataset.thermalLayout="+json.dumps(mode))
            if self.nav:self.nav.sync()
        self._width.set_target(count,64 if self.collapsed else 210)

    def layout(self,data):
        if not self.host._local(self.page.url()):return
        if data.get("nativeRailMoving") is True:
            self._pause_native_navigation()
            if "rect" not in data:return
        lang="en" if data.get("lang")=="en" else "uk"
        theme=data.get("theme")
        if theme not in ("light","dark","graphite","warm","white"):theme="light"
        self.reduced=bool(getattr(self.window,"_motion",True) is False or data.get("reduced") is True)
        self.collapsed=data.get("collapsed") is True
        if self.lang!=lang or self.theme!=theme:
            self.lang,self.theme,self.dark=lang,theme,theme in ("dark","graphite")
            for frame in self.frames.values():
                frame.rebuild()
        self.covered=data.get("covered") is True
        moving=data.get("nativeRailMoving") is True
        parent=[] if moving else data.get("nav")
        if self.nav:self.nav.offer_slot(parent)
        entries=None if moving else data.get("childNav")
        if not isinstance(entries,list) or len(entries)!=2 or not self._native_child_scope():entries=([],[])
        from .native_thermal_nav import bound_child_packet, bound_toggle_packet
        toggle=self.nav_children.get("toggle")
        if toggle:
            toggle.offer_slot(bound_toggle_packet(parent,data.get("navToggle"),self.window.view.width(),self.window.view.height(),self.collapsed))
        for kind,packet in zip(("readings","settings"),entries):
            gate=self.nav_children.get(kind)
            if gate:
                scoped=bound_child_packet(parent,packet,self.window.view.width(),self.window.view.height(),self.collapsed,kind)
                gate.offer_slot(scoped)
        self.thermal_settings_visible=(self._native_destination()=="settings" and data.get("thermalSettings") is True)
        key=self.current()
        if key is None:
            self.hide_embedded()
            self.leave_thermal()
            return
        if key!=data.get("pane"):
            self.hide_embedded()
            return
        self.active=key
        rect=data.get("rect")
        self.bounds=self.host._rect(rect)
        edge=data.get("sideEdge")
        self.side_edge=None
        if (not self.bounds.isEmpty() and type(edge) in (int,float) and 35<=edge<=420
                and edge<rect[4]):
            self.side_edge=round(edge*self.window.view.width()/rect[4])
        if self.covered:self.clear_target()
        self.show_panel(key)

    def get(self,key):
        if key not in ("thermal","cpu","gpu","bundle"):raise ValueError("Unknown monitor")
        if key not in self.frames:
            from .panels import Panel,Monitor
            if self.monitor is None:self.monitor=Monitor(self)
            self.frames[key]=Panel(self,key)
        return self.frames[key]

    def show_panel(self,key):
        frame=self.get(key)
        count=len(frame.groups())
        self.geometry_mode(count)
        self.status("docked" if count else "detached")
        if key=="thermal" and self.live:
            from .explorer_grid import refresh
            refresh() # warm the read-only Explorer measurement before a widget can be detached
        if self.bounds.isEmpty() or self.covered or not count:
            frame.hide()
            return
        target=QRect(self.bounds)
        if count==1:
            w=min(target.width(),548)
            target.setX(target.left()+(target.width()-w)//2)
            target.setWidth(w)
        if frame.geometry()!=target:frame.setGeometry(target)
        if frame.isHidden():
            frame.show()
            frame.raise_()
        if frame.rail_join:frame.rail_join.sync()
        if not self._redocking:
            from route_motion import reveal_route
            reveal_route(frame,key,frame.route_targets,self.reduced)
        if self._dock_cue and self._dock_cue.isVisible():self._dock_cue.raise_()

    def floating(self,key):
        return key in self.frames and self.frames[key].floating

    def detached(self,key):
        return self.floating(key) or (key in ("cpu","gpu") and self.floating("bundle"))

    def focus(self,key):
        frame=self.frames.get(key)
        if frame:
            if frame.isMinimized():frame.setWindowState(frame.windowState() & ~Qt.WindowState.WindowMinimized)
            frame.show()
            frame.raise_()
            frame.activateWindow()

    def navigate(self):
        self.window.bring_to_front()
        self.host._evaluate("location.hash='#/desktop/thermal'")

    def _origin(self,screen,size,anchor,key):
        from .thermal_geometry import safe_point
        area=work_area(screen)
        if anchor is None:
            anchor=self.window.mapToGlobal(QPoint(self.window.width()+22,74))
            if key=="gpu":anchor+=QPoint(18,19)
            if anchor.x()+size.width()>area.right():
                anchor.setX(area.right()-size.width()-(36 if key=="cpu" else 8))
        return safe_point(anchor,size,area)

    def detach(self,key,point=None,held=False):
        if self.closing or key not in ("cpu","gpu") or self.detached(key):return
        from .thermal_drag import screen_at
        pan=self.get(key)
        screen=screen_at(point,self.window.screen()) if point is not None else self.window.screen()
        target=point-QPoint(112,12) if point is not None else None
        self._open(pan,screen,target,False)
        self.update_dock()
        # Attach drag uses the native system move just for the first pointer gesture;
        # the detached title/dot handle supplies merging & preview from then on.
        if point is not None and held:pan.dragger.continue_pull(point)

    def _open(self,frame,screen,point,glance):
        anchor=self._origin(screen,frame.full_size(work_area(screen)),point,frame.key)
        frame.start_floating(anchor,screen,glance)
        self.focus(frame.key)
        frame.reveal()

    def _remove(self,key):
        w=self.frames.pop(key,None)
        if w:
            w.hide()
            w.floating=False
            w.deleteLater()

    def update_dock(self):
        frame=self.get("thermal")
        frame.sync_docked_cards()
        if self.active=="thermal":
            self.show_panel("thermal")

    def dock(self,key):
        if self.closing or not self.floating(key):return
        self.clear_target()
        give=self.frames.pop(key)
        self._redocking=True
        try:self.update_dock()
        finally:self._redocking=False
        self._retire_dragged(give)
        if self.current()!="thermal":
            self.navigate()
        else:
            self.window.bring_to_front()

    def dock_all(self):
        if self.closing:return
        self.clear_target()
        for key in ("cpu","gpu","bundle"):
            if self.floating(key):self._remove(key)
        self.update_dock()

    def _retire_dragged(self,w):
        w.floating=False
        w.dragger.clear()
        w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)
        self._retiring.append(w)
        def settled():
            if w in self._retiring:self._retiring.remove(w)
            w.hide();w.deleteLater()
        if self.reduced or not w.isVisible() or QApplication.platformName()!="windows":
            settled()
            return
        w.lower()
        dusk=QVariantAnimation(w)
        dusk.setDuration(132)
        dusk.setStartValue(1.0);dusk.setEndValue(0.0)
        dusk.setEasingCurve(QEasingCurve.Type.OutCubic)
        dusk.valueChanged.connect(w.setWindowOpacity)
        dusk.finished.connect(settled)
        dusk.start()

    def combine(self,mover,target,side=None):
        """Keep the stationary native HWND. Only the moved window fades out."""
        if self.closing or self.floating("bundle") or {mover.key,target.key}!={"cpu","gpu"}:return
        if not mover.floating or not target.floating or mover.glance!=target.glance:return
        side=side or ("bottom" if target.glance else "right")
        self.clear_target()
        spot,screen,mini=target.pos(),target.screen(),target.glance
        beyond=side in ("left","top")
        order=(mover.key,target.key) if beyond else (target.key,mover.key)
        hold=self.frames.pop(target.key)
        give=self.frames.pop(mover.key)
        picture=hold.capture_surface()
        self.frames["bundle"]=hold
        hold.order=order
        hold.key="bundle"
        old=hold.size()
        hold.setUpdatesEnabled(False)
        try:hold.rebuild()
        finally:hold.setUpdatesEnabled(True)
        size=hold.preferred(screen)
        if beyond:
            spot-=QPoint(0,max(0,size.height()-old.height())) if mini or size.width()<=old.width() else QPoint(max(0,size.width()-old.width()),0)
        self._retire_dragged(give)
        edge="top" if beyond and (mini or size.width()<=old.width()) else side
        hold.tween_to(hold.target_rect(spot,screen,snap=mini),picture=picture,edge=edge)
        self.focus("bundle")
        self.update_dock()

    def split_bundle(self,direction=1,point=None,horizontal=None,held=False):
        if self.closing or not self.floating("bundle"):return
        self.clear_target()
        hold=self.frames.pop("bundle")
        first,second=hold.groups()
        old,screen,mini=hold.geometry(),hold.screen(),hold.glance
        horizontal=(not mini and (hold.seam is None or hold.seam.horizontal)) if horizontal is None else horizontal
        station,mover=(first,second) if direction>0 else (second,first)
        picture=hold.capture_surface()
        edge="right" if direction>0 else "left" if horizontal else "top"
        hold.key=station
        self.frames[station]=hold
        hold.setUpdatesEnabled(False)
        try:hold.rebuild()
        finally:hold.setUpdatesEnabled(True)
        size=hold.preferred(screen)
        position=old.topLeft()
        if direction<0:
            position+=QPoint(max(0,old.width()-size.width()),0) if horizontal else QPoint(0,max(0,old.height()-size.height()))
        to=hold.target_rect(position,screen,mini)
        hold.tween_to(to,picture=picture,edge=edge)
        from .thermal_drag import screen_at
        new=self.get(mover)
        moving_screen=screen_at(point,screen) if point is not None else screen
        nominal=new.full_size(work_area(moving_screen))
        if point is not None:
            where=point-QPoint(nominal.width()//2,8 if horizontal else 20)
            if moving_screen is screen:
                if horizontal and direction>0:where.setX(max(where.x(),to.right()+9))
                if horizontal and direction<0:where.setX(min(where.x(),to.left()-nominal.width()-9))
                if not horizontal and direction>0:where.setY(max(where.y(),to.bottom()+9))
                if not horizontal and direction<0:where.setY(min(where.y(),to.top()-(68 if mini else nominal.height())-9))
        elif horizontal:
            where=to.topLeft()+QPoint(to.width()+12 if direction>0 else -nominal.width()-12,0)
        else:
            where=to.topLeft()+QPoint(0,to.height()+10 if direction>0 else -(68 if mini else nominal.height())-10)
        self._open(new,moving_screen,where,mini)
        self.update_dock()
        if held and point is not None:new.dragger.continue_pull(point)

    def keyboard_join_split(self,w):
        if w.key=="bundle":self.split_bundle()
        else:
            other=self.frames.get("gpu" if w.key=="cpu" else "cpu")
            if other:self.combine(w,other)

    def _edge_location(self,mover,point):
        if self.closing:return None
        frame=mover.geometry()
        current=self._drag_target
        if mover.key in ("cpu","gpu"):
            other=self.frames.get("gpu" if mover.key=="cpu" else "cpu")
            if other and other.floating and other.isVisible() and not other.isMinimized() and other.glance==mover.glance:
                target=other.geometry()
                sides=("top","bottom") if other.glance else ("left","right")
                for side in sides:
                    value=(other,side)
                    if near_edge(frame,target,point,side,35 if current==value else 24,cursor=False):
                        return value
        if (self.active=="thermal" and not self.covered and self.window.isVisible() and
                not self.window.isMinimized() and
                near_edge(frame,self.window.frameGeometry(),point,"right",
                          40 if current and current[0] is self.window else 29)):
            return (self.window,"right")
        return None

    def preview(self,mover,point):
        need=self._edge_location(mover,point)
        if need==self._drag_target:return
        self.clear_target()
        if need is None:return
        target,side=need
        self._drag_target=need
        if target is self.window:
            if self._dock_cue is None:
                from .thermal_drag import EdgeCue
                self._dock_cue=EdgeCue(self.window,self)
            cue=self._dock_cue
        else:cue=target.cue
        cue.together(side)

    def clear_target(self):
        target=self._drag_target
        self._drag_target=None
        if target:
            item=target[0]
            cue=self._dock_cue if item is self.window else item.cue
            if cue:cue.together()

    def drop(self,mover,point):
        drop=self._edge_location(mover,point)
        self.clear_target()
        if drop is None:return False
        if drop[0] is self.window:self.dock(mover.key)
        else:self.combine(mover,drop[0],drop[1])
        return True

    def dispose(self):
        self.clear_target()
        self.closing=True
        self.native_timer.stop()
        if self.nav:self.nav.dispose()
        for gate in self.nav_children.values():gate.dispose()
        self.nav_children.clear()
        self._width.stop()
        self.window.removeEventFilter(self)
        if self.monitor:self.monitor.stop()
        self.host.channel.deregisterObject(self.relay)
        if self._dock_cue:self._dock_cue.deleteLater()
        for key in tuple(self.frames):self._remove(key)
        for p in tuple(self._retiring):
            p.hide();p.deleteLater()
        self._retiring.clear()
