"""Pure work-area geometry and native right-edge expansion for thermal panes."""
from __future__ import annotations
from PySide6.QtCore import QObject, QPoint, QRect, QSize, QVariantAnimation, QTimer, Qt, QEvent, QEasingCurve, QSignalBlocker

DONOR_WIDTH=330
DONOR_GAP=12
MINI_WIDTH=272

def donor_size(groups, cores=6, limit=None):
    """Client-area sizes, in logical px; stack on monitors narrower than two cards."""
    groups=tuple(groups)
    rows=max(1,min(int(cores or 6),128))
    heights={"cpu":206+20*(3+rows+(2 if rows>8 else 1)),"gpu":326}
    if len(groups)<2:
        w,h=DONOR_WIDTH,heights.get(next(iter(groups),""),108)
    elif limit is not None and limit.width()<DONOR_WIDTH*2+DONOR_GAP:
        w,h=DONOR_WIDTH,sum(heights[g] for g in groups)+DONOR_GAP
    else:
        w,h=DONOR_WIDTH*2+DONOR_GAP,max(heights[g] for g in groups)
    return QSize(min(w,max(1,limit.width())),min(h,max(1,limit.height()))) if limit else QSize(w,h)

def mini_size(groups, work):
    return QSize(max(1,min(work.width(),MINI_WIDTH)), max(1,min(work.height(),91 if len(groups)>1 else 68)))

def work_area(screen, margin=0):
    area=screen.availableGeometry()
    return area.adjusted(margin,margin,-margin,-margin) if min(area.width(),area.height())>margin*2 else area

def closest_screen(point, screens):
    """Qt's Windows logical desktop may be discontinuous (different per-monitor DPI)."""
    def distance(s):
        g=s.geometry()
        dx=max(g.left()-point.x(),0,point.x()-g.right())
        dy=max(g.top()-point.y(),0,point.y()-g.bottom())
        return dx*dx+dy*dy
    return min(screens,key=distance,default=None)

def icon_grid(screen):
    """Windows icon spacing on this monitor, read-only; no Explorer settings written."""
    ratio=max(.5,float(screen.devicePixelRatio()))
    try:
        import ctypes as ct
        class IconMetrics(ct.Structure):
            _fields_=[("size",ct.c_uint32),("horizontal",ct.c_int32),("vertical",ct.c_int32),
                      ("title_wrap",ct.c_int32),("font",ct.c_byte*92)]  # LOGFONTW
        api=ct.WinDLL("user32.dll",winmode=0x800)
        m=IconMetrics()
        m.size=ct.sizeof(m)
        dpi=round(96*ratio)
        fn=api.SystemParametersInfoForDpi
        fn.argtypes=(ct.c_uint32,ct.c_uint32,ct.c_void_p,ct.c_uint32,ct.c_uint32)
        fn.restype=ct.c_int
        if fn(0x002D,m.size,ct.byref(m),0,dpi): # SPI_GETICONMETRICS
            x,y=round(m.horizontal/ratio),round(m.vertical/ratio)
            if 32<=x<=320 and 32<=y<=320:return QPoint(x,y)
        fn=api.GetSystemMetricsForDpi
        fn.argtypes=(ct.c_int,ct.c_uint32);fn.restype=ct.c_int
        x,y=(round(fn(i,dpi)/ratio) for i in (38,39))
        if 32<=x<=320 and 32<=y<=320:return QPoint(x,y)
    except (AttributeError,OSError,TypeError,ValueError):
        pass
    return QPoint(76,76)

def desktop_icon_grid(screen):
    """Actual shell origin and pitch if measured; Windows metrics/work-area otherwise."""
    from .explorer_grid import for_monitor
    actual=for_monitor(screen)
    if actual:
        pitch,origin=actual
        return QPoint(*pitch),QPoint(*origin)
    return icon_grid(screen),screen.availableGeometry().topLeft()

def safe_point(origin, size, area, grid=None, anchor=None):
    """Snap to the nearest reachable cell. Dock/taskbar origin may differ from (0,0)."""
    def axis(x,lo,hi,length,pitch,start):
        end=max(lo,hi+1-length)
        if pitch:
            first=start+((lo-start+pitch-1)//pitch)*pitch
            last=start+((end-start)//pitch)*pitch
            if first<=last:return max(first,min(last,start+((x-start+pitch//2)//pitch)*pitch))
        return max(lo,min(end,x))
    anchor=area.topLeft() if anchor is None else anchor
    return QPoint(axis(origin.x(),area.left(),area.right(),size.width(),grid.x() if grid else 0,anchor.x()),
                  axis(origin.y(),area.top(),area.bottom(),size.height(),grid.y() if grid else 0,anchor.y()))

def snap_point(point,size,work,grid,other_rects=(),anchor=None):
    """Closest legal grid position, with a free slot preferred to overlapping another widget."""
    result=safe_point(point,size,work,grid,anchor)
    if not any(QRect(result,size).intersects(r) for r in other_rects):
        return result
    xp,yp=max(1,grid.x()),max(1,grid.y())
    candidates={safe_point(result+QPoint(x*xp,y*yp),size,work,grid,anchor).toTuple()
                for x in range(-6,7) for y in range(-6,7) if abs(x)+abs(y)<=7}
    def key(p):
        x,y=p
        return ((x-point.x())**2+(y-point.y())**2,abs(x-point.x()),y,x)
    for x,y in sorted(candidates,key=key):
        p=QPoint(x,y)
        if not any(QRect(p,size).intersects(r) for r in other_rects):
            return p
    return result  # There is no collision-free cell on a tiny display.

def snap_desktop(point,size,screen,other_rects=()):
    """Physical-pixel Explorer lattice, rounded once per result, including edge stops.

    Interior positions have the actual Shell pitch, not rounded logical cells.
    A widget is wider than one icon: allow its trailing edge to reach the work
    area, even when there is no *whole* grid cell between the last cell and edge.
    """
    from .explorer_grid import physical_lattice
    wa=screen.availableGeometry(); sg=screen.geometry()
    ratio=max(.5,float(screen.devicePixelRatio()))
    gx,gy=sg.x(),sg.y()
    def native(x,base):return base+round((x-base)*ratio)
    def logical(x,base):return base+round((x-base)/ratio)
    lattice=physical_lattice(screen)
    if lattice is None:
        cell=icon_grid(screen)
        pitch=(max(1,round(cell.x()*ratio)),max(1,round(cell.y()*ratio)))
        anchor=(native(wa.x(),gx),native(wa.y(),gy))
    else:pitch,anchor,_=lattice
    def stops(value,first,last,step,origin,base):
        lo=native(first,base);hi=native(last,base)
        if hi<=lo:return (first,)
        # Interior grid and edge captures are distinct. Do not insert a sliver
        # beside the true first cell if it is already flush (e.g. 2px).
        n0=-((origin-lo)//step);n1=(hi-origin)//step
        seq=[origin+n*step for n in range(n0,n1+1)]
        tolerance=max(2,round(3*ratio))
        if not seq or seq[0]-lo>tolerance:seq.insert(0,lo)
        if hi-seq[-1]>tolerance:seq.append(hi)
        return tuple(dict.fromkeys(max(first,min(last,logical(v,base))) for v in seq))
    xs=stops(point.x(),wa.left(),max(wa.left(),wa.right()+1-size.width()),pitch[0],anchor[0],gx)
    ys=stops(point.y(),wa.top(),max(wa.top(),wa.bottom()+1-size.height()),pitch[1],anchor[1],gy)
    # Typical screens have only a few hundred cells. Explore nearest rows/columns
    # lazily; choose the true nearest *unoccupied* cell without an arbitrary radius.
    import heapq
    xs=sorted(xs,key=lambda x:(abs(point.x()-x),x));ys=sorted(ys,key=lambda y:(abs(point.y()-y),y))
    def entry(i,j):return ((xs[i]-point.x())**2+(ys[j]-point.y())**2,i,j)
    queue=[entry(i,0) for i in range(len(xs))];heapq.heapify(queue)
    while queue:
        _,i,j=heapq.heappop(queue);probe=QPoint(xs[i],ys[j])
        if not any(QRect(probe,size).intersects(other) for other in other_rects):return probe
        if j+1<len(ys):heapq.heappush(queue,entry(i,j+1))
    return QPoint(xs[0],ys[0])


def near_edge(moving, target, point, side, pad=27, cursor=True):
    """A true edge target, with hysteresis from the caller; no click-through center."""
    if moving.isEmpty() or target.isEmpty():return False
    if side in ("top","bottom"):
        over=min(moving.right(),target.right())-max(moving.left(),target.left())+1
        if over<min(42,min(moving.width(),target.width())//2):return False
        dy=moving.bottom()-target.top()+1 if side=="top" else moving.top()-target.bottom()-1
        return abs(dy)<=pad
    overlap=min(moving.bottom(),target.bottom())-max(moving.top(),target.top())+1
    needed=min(28,min(moving.height(),target.height())//2)
    if overlap<needed:return False
    if side=="right":
        edge=target.right()+1
        return abs(moving.left()-edge)<=pad or (cursor and abs(edge-point.x())<=pad and
            target.top()-pad<=point.y()<=target.bottom()+pad)
    edge=target.left()-1
    return abs(moving.right()-edge)<=pad or (cursor and abs(edge-point.x())<=pad and
        target.top()-pad<=point.y()<=target.bottom()+pad)

def desired_hub_width(count, side, work_width, original_width):
    """Never grow on detach or ask the desktop for less than its visible rail plus panel."""
    if count>=2:return max(1,min(work_width,original_width))
    return max(1,min(work_width,original_width,(548 if count else 0)+side))


class WidthMotion(QObject):
    """Resize the existing HWND horizontally; never replace/hide a top-level window."""
    def __init__(self, owner):
        super().__init__(owner)
        self.owner=owner
        self.win=owner.window
        self.original=None
        self.frozen_min=None
        self.target=None
        self.count=2
        self.rail=210
        self.anim=QVariantAnimation(self)
        self.anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.anim.valueChanged.connect(self._apply_width)
        self.anim.finished.connect(self._end)
        self.win.installEventFilter(self)

    def eventFilter(self,obj,event):
        if event.type() in (QEvent.Type.WindowStateChange,QEvent.Type.ScreenChangeInternal):
            QTimer.singleShot(0,self.recheck)
        return False

    def recheck(self):
        if self.owner.closing:
            return
        self.set_target(self.count,self.rail)

    def _desktop_width(self):
        w=self.win
        screen=w.screen()
        frame_extra=max(0,w.frameGeometry().width()-w.width())
        return max(1,screen.availableGeometry().width()-frame_extra-8)

    def set_target(self,count,rail):
        w=self.win
        self.count,self.rail=count,rail
        if w.isMaximized() or w.isFullScreen() or w.isMinimized():
            self.anim.stop()
            self.target=None
            return  # don't interfere with a Windows-managed position/state
        if count>=2 and self.original is None:
            return
        if self.original is None:
            self.original=w.width()
            self.frozen_min=w.minimumSize()
        target=desired_hub_width(count,rail,self._desktop_width(),self.original)
        if target==self.target and self.anim.state()==self.anim.State.Running:
            return
        self.anim.stop()
        self.target=target
        w.setMinimumWidth(min(w.minimumWidth(),target))
        if w.width()==target or self.owner.reduced or not w.isVisible():
            self._apply_width(target)
            self._end()
        else:
            # Reused QVariantAnimation still holds the previous final time.
            # Reconfigure at t=0 without emitting transient old/new endpoints.
            with QSignalBlocker(self.anim):
                self.anim.setCurrentTime(0)
                self.anim.setDuration(278)
                self.anim.setStartValue(w.width())
                self.anim.setEndValue(target)
            self.anim.start()

    def _apply_width(self,value):
        w=self.win
        if w.isMaximized() or w.isFullScreen() or w.isMinimized():return
        width=int(value)
        frame=w.frameGeometry()
        available=w.screen().availableGeometry()
        overflow=frame.left() + width + max(0,frame.width()-w.width()) - available.right()-1
        if overflow>0 and frame.left()>available.left():
            w.move(w.pos()-QPoint(min(overflow,frame.left()-available.left()),0))
        w.resize(width,w.height())

    def _end(self):
        if self.count>=2 and self.frozen_min is not None:
            self.win.setMinimumSize(QSize(min(self.frozen_min.width(),self._desktop_width()),
                                          self.frozen_min.height()))
            self.original=self.frozen_min=None
            self.target=None
        self.owner.width_settled()

    def stop(self):
        self.anim.stop()
        self.win.removeEventFilter(self)
