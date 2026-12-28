"""Transparent, monochromatic navigation wheel; animation never affects hits."""
import math
from PySide6 import QtCore, QtGui, QtWidgets
from . import ui_style


def sector_at(x, y, count, inner=42, outer=150):
    if count <= 0:
        return -1
    radius = math.hypot(x,y)
    if radius < inner or radius > outer:
        return -1
    return int(((math.degrees(math.atan2(y,x))+90+180/count) % 360) // (360/count))


def rounded_sector(center,inner,outer,start,end,radius):
    """Clockwise annular polygon with small quadratic corner transitions."""
    def point(r,a):
        a=math.radians(a)
        return center+QtCore.QPointF(r*math.cos(a),r*math.sin(a))
    steps=32
    points=([point(outer,start+(end-start)*i/steps) for i in range(steps+1)]+
            [point(inner,end-(end-start)*i/steps) for i in range(steps+1)])
    path=QtGui.QPainterPath()
    for i,p in enumerate(points):
        previous,following=points[i-1],points[(i+1)%len(points)]
        def offset(other):
            delta=other-p;length=math.hypot(delta.x(),delta.y())
            return p+delta*(min(radius,length/2)/length)
        entry,exit=offset(previous),offset(following)
        if i==0:path.moveTo(entry)
        else:path.lineTo(entry)
        path.quadTo(p,exit)
    path.closeSubpath()
    return path


def draw_icon(painter,rect,index):
    """Monochromatic vector symbols; the caller supplies the theme pen."""
    painter.save();painter.translate(rect.topLeft());painter.scale(rect.width()/24,rect.height()/24)
    line=lambda a,b:painter.drawLine(QtCore.QPointF(*a),QtCore.QPointF(*b))
    def polygon(points):
        painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(*p) for p in points]))
    if index==0 or index=='obj':
        polygon([(3,7),(12,2),(21,7),(21,17),(12,22),(3,17)])
        for a,b in [((3,7),(12,12)),((21,7),(12,12)),((12,12),(12,22))]:line(a,b)
    elif index==1 or index=='camera':
        painter.drawRoundedRect(QtCore.QRectF(2,8,15,12),2,2)
        polygon([(17,11),(23,8),(23,20),(17,17)])
        for x in (6,13):painter.drawEllipse(QtCore.QPointF(x,5),3,3)
    elif index==2:
        painter.drawEllipse(QtCore.QPointF(12,12),5,5)
        for a in range(0,360,45):
            angle=math.radians(a)
            line((12+8*math.cos(angle),12+8*math.sin(angle)),(12+11*math.cos(angle),12+11*math.sin(angle)))
    elif index==3 or index=='stage':
        polygon([(2,7),(12,2),(22,7),(12,12)])
        for y in (12,17):
            path=QtGui.QPainterPath(QtCore.QPointF(2,y));path.lineTo(12,y+5);path.lineTo(22,y);painter.drawPath(path)
    elif index==4:
        painter.drawRoundedRect(QtCore.QRectF(2,5,20,17),2,2)
        line((2,10),(22,10));polygon([(10,13),(16,16),(10,19)])
        for x in (5,11,17):line((x,5),(x+2,9))
    elif index==5:
        painter.drawRoundedRect(QtCore.QRectF(8,2,14,14),2,2)
        painter.drawRoundedRect(QtCore.QRectF(2,8,14,14),2,2)
    elif index==6 or index=='batch':
        polygon([(2,5),(12,12),(2,19)]);polygon([(12,5),(22,12),(12,19)])
    elif index=='next':
        polygon([(6,5),(14,12),(6,19)])
        polygon([(13,5),(21,12),(13,19)])
    elif index=='prev':
        polygon([(11,5),(3,12),(11,19)])
        polygon([(18,5),(10,12),(18,19)])
    elif index=='edit':
        line((3,6),(21,6));line((3,18),(21,18))
        painter.drawRoundedRect(QtCore.QRectF(13,3,4,6),1,1)
        painter.drawRoundedRect(QtCore.QRectF(7,15,4,6),1,1)
    elif index=='add':
        line((12,5),(12,19))
        line((5,12),(19,12))
    else:
        line((12,6),(5,18));line((12,6),(20,18))
        for x,y in ((12,4),(4,20),(21,20)):painter.drawEllipse(QtCore.QPointF(x,y),3,3)
    painter.restore()


class NavigationPie(QtWidgets.QDialog):
    def __init__(self,labels,parent,title='Navigate',subtext='Esc closes',icons=None):
        super().__init__(parent,QtCore.Qt.WindowType.Popup | QtCore.Qt.WindowType.FramelessWindowHint |
                         QtCore.Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground,True)
        self.setAutoFillBackground(False)
        self.labels=labels;self.selected=-1;self.hovered=-1
        self.title=title;self.subtext=subtext;self.icons=icons
        if parent is not None:self.setFont(parent.font())
        self.ensurePolished()
        self.scale=.9*max(1.,self.fontMetrics().height()/16.)
        self.outer=190*self.scale;self.inner=65*self.scale
        self.margin=14*self.scale;self.pop=6*self.scale
        size=math.ceil((self.outer+self.margin)*2)
        self.setFixedSize(size,size);self.center=QtCore.QPointF(size/2,size/2)
        self.setMouseTracking(True)
        self.setWindowTitle(self.title or 'Shot navigation')
        self.setAccessibleName((self.title or 'Shot navigation')+': use mouse, arrow keys, or numbers 1 to '+str(len(labels)))
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self._content_font=ui_style.scaled_font(self.font(),.9)
        self._content_font.setUnderline(False);self._content_font.setStrikeOut(False)
        self._motion=[0.]*len(labels)
        self._paths=[];self._edges=[];self._directions=[]
        if len(labels)==1:
            ring=QtGui.QPainterPath()
            ring.addEllipse(self.center,self.outer,self.outer)
            hole=QtGui.QPainterPath()
            hole.addEllipse(self.center,self.inner,self.inner)
            self._paths.append(ring.subtracted(hole))
            edge=QtGui.QPainterPath()
            edge.addEllipse(QtCore.QRectF(self.center.x()-self.outer+1,self.center.y()-self.outer+1,
                                          2*(self.outer-1),2*(self.outer-1)))
            self._edges.append(edge)
            self._directions.append(QtCore.QPointF(0.0,-1.0))
        elif len(labels)>1:
            step=360/len(labels);gap=1.2
            for i in range(len(labels)):
                angle=i*step-90;start=angle-step/2+gap;end=angle+step/2-gap
                self._paths.append(rounded_sector(self.center,self.inner,self.outer,start,end,3*self.scale))
                edge=QtGui.QPainterPath()
                rect=QtCore.QRectF(self.center.x()-self.outer+1,self.center.y()-self.outer+1,
                                   2*(self.outer-1),2*(self.outer-1))
                edge.arcMoveTo(rect,-start-1);edge.arcTo(rect,-start-1,-(end-start-2))
                self._edges.append(edge)
                self._directions.append(QtCore.QPointF(math.cos(math.radians(angle)),math.sin(math.radians(angle))))
        self.animation=QtCore.QVariantAnimation(self)
        self.animation.setDuration(110);self.animation.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        self.animation.setStartValue(0.);self.animation.setEndValue(1.)
        self.animation.valueChanged.connect(self.animate)
        ui_style.install(self,paint_only=True)

    def show_at(self,point):
        screen=QtGui.QGuiApplication.screenAt(point) or QtGui.QGuiApplication.primaryScreen()
        if screen is None:
            self.move(round(point.x()-self.center.x()),round(point.y()-self.center.y()))
            return
        bounds=screen.availableGeometry()
        self.move(max(bounds.left(),min(round(point.x()-self.center.x()),bounds.right()-self.width()+1)),
                  max(bounds.top(),min(round(point.y()-self.center.y()),bounds.bottom()-self.height()+1)))

    def hit(self,point):
        # Gaps and pop-out are visual only; logical sectors remain continuous.
        return sector_at(point.x()-self.center.x(),point.y()-self.center.y(),len(self.labels),self.inner,self.outer)

    def set_hovered(self,index):
        if index==self.hovered:return
        previous=self.hovered
        self.animation.stop();self._start=list(self._motion)
        self._target=[1. if i==index else 0. for i in range(len(self.labels))]
        self.hovered=index
        affected={i for i,(a,b) in enumerate(zip(self._start,self._target)) if a!=b}
        affected.update(i for i in (previous,index) if i>=0)
        self._dirty=QtGui.QRegion()
        for i in affected:
            rect=self._paths[i].boundingRect().adjusted(-self.pop-3,-self.pop-3,self.pop+3,self.pop+3)
            self._dirty |= QtGui.QRegion(rect.toAlignedRect())
        self.update(self._dirty);self.animation.start()

    def animate(self,value):
        self._motion=[a+(b-a)*value for a,b in zip(self._start,self._target)]
        self.update(self._dirty)

    def paintEvent(self,event):
        c=ui_style.radial_colors(self)
        painter=QtGui.QPainter(self);painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setFont(self._content_font)
        # Clear the dirty area so a returning slice cannot leave a painted trail.
        painter.setClipRegion(event.region())
        painter.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(event.rect(),QtCore.Qt.GlobalColor.transparent)
        painter.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_SourceOver)
        fh=painter.fontMetrics().height()
        icon=20*self.scale
        single_ring = len(self.labels) == 1
        for i,label in enumerate(self.labels):
            if single_ring:
                bounds=self._paths[i].boundingRect().adjusted(-self.pop-3,-self.pop-3,self.pop+3,self.pop+3)
            else:
                offset=self._directions[i]*(self.pop*self._motion[i])
                bounds=self._paths[i].boundingRect().translated(offset).adjusted(-3,-3,3,3)
            if not event.region().intersects(bounds.toAlignedRect()):continue
            painter.save()
            if single_ring:
                factor=1.0+(self.pop/self.outer)*self._motion[i]
                painter.translate(self.center)
                painter.scale(factor,factor)
                painter.translate(-self.center)
            else:
                painter.translate(offset)
            fill=ui_style.mix(c['slice'],c['hover'],self._motion[i])
            painter.setPen(QtGui.QPen(c['border'],.8*self.scale));painter.setBrush(fill)
            painter.drawPath(self._paths[i])
            if i==self.hovered and self.isEnabled():
                pen=QtGui.QPen(c['accent'],2*self.scale);pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
                painter.setPen(pen);painter.setBrush(QtCore.Qt.BrushStyle.NoBrush);painter.drawPath(self._edges[i])
            ink=ui_style.readable(fill,c['text']) if self.isEnabled() else c['disabled']
            painter.setPen(QtGui.QPen(ink,1.4));painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            anchor=self.center+self._directions[i]*((self.outer+self.inner)/2+5*self.scale)
            icon_id=self.icons[i] if self.icons and i<len(self.icons) else i
            draw_icon(painter,QtCore.QRectF(anchor.x()-icon/2,anchor.y()-icon-fh/2-7*self.scale,icon,icon),icon_id)
            painter.setPen(ink)
            align=QtCore.Qt.AlignmentFlag.AlignCenter
            painter.drawText(QtCore.QRectF(anchor.x()-40*self.scale,anchor.y()-fh/2-4*self.scale,80*self.scale,fh),align,str(i+1))
            text_rect=QtCore.QRectF(anchor.x()-42*self.scale,anchor.y()+fh/2-1*self.scale,84*self.scale,2*fh+2*self.scale)
            painter.drawText(text_rect,QtCore.Qt.AlignmentFlag.AlignHCenter|QtCore.Qt.AlignmentFlag.AlignTop|QtCore.Qt.TextFlag.TextWordWrap,label)
            painter.restore()
        hub=self.inner-6*self.scale
        painter.setPen(QtCore.Qt.PenStyle.NoPen);painter.setBrush(c['hub'])
        painter.drawEllipse(self.center,hub,hub)
        ink=ui_style.readable(c['hub'],c['text']) if self.isEnabled() else c['disabled']
        painter.setPen(ink);font=QtGui.QFont(self._content_font);font.setBold(True);painter.setFont(font)
        cx,cy=self.center.x(),self.center.y()
        max_w=2*hub-10*self.scale
        title_text=self.title or ''
        title_font=QtGui.QFont(font)
        if QtGui.QFontMetrics(title_font).horizontalAdvance(title_text)>max_w and max_w>0:
            ratio=max(0.65,max_w/max(1,QtGui.QFontMetrics(title_font).horizontalAdvance(title_text)))
            title_font=ui_style.scaled_font(font,ratio)
        painter.setFont(title_font)
        tfh=painter.fontMetrics().height()
        elided_title=painter.fontMetrics().elidedText(title_text,QtCore.Qt.TextElideMode.ElideRight,max(0,int(max_w)))
        painter.drawText(QtCore.QRectF(cx-hub+4,cy-tfh-1*self.scale,2*hub-8,tfh+2),QtCore.Qt.AlignmentFlag.AlignCenter,elided_title)
        sub_font=ui_style.scaled_font(self._content_font,.9);sub_font.setBold(False);painter.setFont(sub_font)
        sfh=painter.fontMetrics().height()
        elided_sub=painter.fontMetrics().elidedText(self.subtext or '',QtCore.Qt.TextElideMode.ElideRight,max(0,int(max_w)))
        painter.drawText(QtCore.QRectF(cx-hub+4,cy+2*self.scale,2*hub-8,sfh+2),QtCore.Qt.AlignmentFlag.AlignCenter,elided_sub)

    def mouseMoveEvent(self,event):self.set_hovered(self.hit(event.position()))

    def leaveEvent(self,event):
        self.set_hovered(-1);super().leaveEvent(event)

    def mouseReleaseEvent(self,event):
        if event.button()!=QtCore.Qt.MouseButton.LeftButton:
            self.reject();return
        index=self.hit(event.position())
        if index>=0:self.selected=index;self.accept()
        else:self.reject()

    def keyPressEvent(self,event):
        key=event.key();first=QtCore.Qt.Key.Key_1
        count=len(self.labels)
        if count and first<=key<first+count:
            self.selected=key-first;self.accept()
        elif count and key in (QtCore.Qt.Key.Key_Left,QtCore.Qt.Key.Key_Up,QtCore.Qt.Key.Key_Right,QtCore.Qt.Key.Key_Down):
            if self.hovered<0:
                target=(count-1) if key in (QtCore.Qt.Key.Key_Left,QtCore.Qt.Key.Key_Up) else 0
            else:
                delta=-1 if key in (QtCore.Qt.Key.Key_Left,QtCore.Qt.Key.Key_Up) else 1
                target=(self.hovered+delta)%count
            self.set_hovered(target)
        elif key in (QtCore.Qt.Key.Key_Return,QtCore.Qt.Key.Key_Enter) and self.hovered>=0:
            self.selected=self.hovered;self.accept()
        else:super().keyPressEvent(event)
