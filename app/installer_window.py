"""Full-screen Wayland destination picker for the PepisOs console."""
from language import tr
import json
import re
import subprocess
import threading

import gi
gi.require_version('Gtk','3.0')
gi.require_version('Gdk','3.0')
from gi.repository import Gdk, GLib, Gtk
from console_theme import install, section

STYLE = b"""
 .disk-heading, .figure {font-weight:bold; color:#e8c788;}
.partition-name,.partition-info,.eyebrow {font-size:12px;}
.partition-name,.figure,.destination {font-family:"DejaVu Sans Mono",monospace;}
.partition-info {color:#bac1b8;}
.destination {font-weight:bold;font-size:17px;}
.eyebrow {color:#c9ae80;font-weight:bold;}
.drive,.preview {background-image:linear-gradient(135deg,#253331,#182326);
 border:1px solid #977b53;border-radius:8px;padding:8px;}
.preview {border-left:3px solid #c8a265;}
.idle-drive {background:#202525;border-color:#515858;}
.neutral label,.idle-drive label {color:#a7adab;}
.target {padding:4px 7px;border-radius:5px;}
button.available {background:#243931;border-color:#64816d;}
button.picked {background:#483c29;border:2px solid #e6c287;padding:3px 6px;}
.mode-tile {padding:2px;border-radius:9px;}
.mode-tile label {font-size:16px;font-weight:bold;}
.mode-tile:checked {background-image:linear-gradient(145deg,#465543,#2a4036);border-color:#e8c788;}
.compact .mode-tile label {font-size:13px;}
.preview {padding:12px;border-left:4px solid #d5ac6d;background-image:linear-gradient(115deg,#273e38,#1b282a 70%,#2d3029);}
.tag {font-size:12px;font-weight:bold;color:#f6dfa9;background:#3c372b;border:1px solid #8e744e;border-radius:4px;padding:3px 7px;}
levelbar.allocation trough {min-height:8px;padding:0;background:#142022;border:1px solid #6f6651;border-radius:4px;}
levelbar.allocation block.filled {background:#bb985d;border:0;border-radius:3px;}
levelbar.allocation block.empty {background:#385448;border:0;border-radius:3px;}
.impact-row {padding:5px 8px;border-radius:5px;}
.impact-row.picked {background:#3e3426;border-left:3px solid #e8bd79;}
.impact-row.picked label {color:#f4d396;}
.impact-row.neutral {background:#232626;}
.impact-row.neutral label {color:#a7aaaa;}
.notice {padding:12px 18px;background:#302a22;border:2px solid #dbb573;border-radius:9px;}
progressbar.usage trough, progressbar.usage progress {min-height:4px;border-radius:2px;}
.available progressbar.usage progress {background:#7dbea2;border-color:#86c5a5;}
.picked progressbar.usage progress {background:#d6b475;border-color:#ebce99;}
.neutral progressbar.usage progress,.idle-drive progressbar.usage progress {background:#78807d;border-color:#78807d;}
scale trough {background:#111c1e; min-height:7px; border:1px solid #716046;border-radius:5px;}
scale highlight {background:#618d73;}
scale slider {min-width:17px;min-height:17px;border-radius:50%;border:1px solid #eed39d;background-image:linear-gradient(#f4dea9,#b38a51);}
progressbar trough {min-height: 15px; background: #0c1112; border-radius: 5px;}
progressbar progress {min-height: 15px; background: #ba9456; border-radius: 5px;}
"""


def label(text='', style=None):
    item=Gtk.Label(label=tr(text), xalign=0)
    item.set_line_wrap(True)
    if style:
        item.get_style_context().add_class(style)
    return item


def option(title,value,enabled,handler=None):
    row=Gtk.Box(spacing=8)
    caption=label(title)
    row.pack_start(caption,True,True,0)
    control=Gtk.Switch(active=value)
    control.set_valign(Gtk.Align.CENTER)
    control.set_sensitive(enabled)
    control.get_accessible().set_name(caption.get_text())
    if handler:control.connect('notify::active',handler)
    row.pack_end(control,False,False,0)
    return row,control


def capacity(size):
    for unit, scale in (('TiB',2**40),('GiB',2**30),('MiB',2**20)):
        if size >= scale:
            return f'{size/scale:.1f} {unit}'
    return f'{size/1024:.0f} KiB'


MODES = {
    'disk': ('Disco intero', 'Disco'),
    'part': ('Singola partizione', 'Partizione'),
    'resize': ('Riduci e affianca', 'Affianca'),
    'upgrade': ('Aggiorna PepisOs', 'Aggiorna'),
}


def glyph(mode, size):
    area = Gtk.DrawingArea()
    area.set_size_request(size, size)
    area.set_halign(Gtk.Align.CENTER)
    area.set_valign(Gtk.Align.CENTER)

    def paint(widget, cr):
        extent=min(widget.get_allocated_width(),widget.get_allocated_height())
        cr.scale(extent/40,extent/40)
        cr.set_source_rgb(.9,.76,.53)
        cr.set_line_width(1.7)
        if mode == 'upgrade':
            cr.arc(20,21,12,-.7,4.6)
            cr.stroke()
            cr.move_to(16,6); cr.line_to(21,9); cr.line_to(16,13)
            cr.move_to(18,19); cr.line_to(20,17); cr.line_to(23,19)
            cr.move_to(20,17); cr.line_to(20,26)
        elif mode == 'disk':
            cr.rectangle(6,5,28,30)
            cr.stroke()
            cr.arc(20,17,8,0,6.283); cr.stroke()
            cr.arc(20,17,2,0,6.283); cr.stroke()
            cr.move_to(31,28); cr.line_to(22,20)
            cr.move_to(10,31); cr.line_to(17,31)
        else:
            cr.rectangle(3,10,34,21); cr.stroke()
            boundary = 13 if mode == 'part' else 24
            cr.set_source_rgb(.42,.7,.56)
            cr.rectangle(6,13,boundary-7,15); cr.fill()
            cr.set_source_rgb(.9,.76,.53)
            cr.move_to(boundary,11); cr.line_to(boundary,30)
            if mode == 'resize':
                cr.move_to(33,20); cr.line_to(26,20); cr.line_to(29,17)
                cr.move_to(26,20); cr.line_to(29,23)
            else:
                cr.move_to(26,11); cr.line_to(26,30)
        cr.stroke()
        return False

    area.connect('draw',paint)
    return area


def allocation_bar():
    bar=Gtk.LevelBar.new_for_interval(0,1)
    bar.add_offset_value('low',0)
    bar.add_offset_value('high',1)
    bar.get_style_context().add_class('allocation')
    return bar


def target_path(plan):
    return plan.get('root') or plan['disk']


def same_plan(left,right):
    # Capacity can change with the copy switches. Disk identity and EFI must still match.
    return left is not None and all(left.get(key)==right.get(key) for key in
        ('disk','root','efi','identity','disk_seq','uuid','root_id','efi_id','resize','upgrade'))


def disk_card(disk, targets, selected, choose, impact=None):
    path = disk['path']
    relevant = [p for p in targets if p['disk']==path]
    by_path = {target_path(p):p for p in reversed(relevant)}
    disk_plan = by_path.get(path)
    chosen = target_path(selected) if selected else None
    def state(key):
        if impact is not None:return 'picked' if key in impact else 'neutral'
        if chosen==key or (chosen==path and key!=path): return 'picked'
        if key in by_path or disk_plan: return 'available'
        return 'neutral'

    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
    card.get_style_context().add_class('drive')
    if not relevant and impact is None:card.get_style_context().add_class('idle-drive')
    def item(body,plan,key,title):
        if impact is not None:
            body.get_style_context().add_class('impact-row')
            body.get_style_context().add_class(state(key))
            return body
        if not plan:
            body.get_style_context().add_class('available' if key==path and relevant else state(key))
            return body
        b=Gtk.Button()
        b.add(body)
        b.set_tooltip_text(tr('Seleziona')+' '+title)
        b.get_accessible().set_name(tr('Seleziona')+' '+title)
        b.get_style_context().add_class('target')
        b.get_style_context().add_class(state(key))
        b.connect('clicked',lambda *_:choose(plan))
        return b

    head = Gtk.Box(spacing=8)
    head.pack_start(label((disk.get('model') or disk['name']).strip(),'disk-heading'),True,True,0)
    head.pack_end(label(capacity(disk['size']),'figure'),False,False,0)
    card.add(item(head,disk_plan,path,path))
    table = disk.get('pttype')
    scheme = {'dos':'MBR','gpt':'GPT'}.get(table, table.upper() if table else tr('Tabella non rilevata'))
    details = [path,scheme]
    if disk.get('tran'): details.append(disk['tran'].upper())
    if disk['system']: details.append(tr('Sistema in uso'))
    card.add(label(' · '.join(details),'partition-info'))
    parts=sorted((p for p in disk.get('children',[]) if p['type']=='part'),key=lambda p:p.get('start') or 0)
    if parts and disk['size']:
        strip=Gtk.DrawingArea()
        strip.set_size_request(-1,20)
        def segments(width):
            for part in parts:
                left=width*int(part.get('start') or 0)*512/disk['size']
                span=width*part['size']/disk['size']
                yield part,left,span
        def draw(w, cr):
            height=w.get_allocated_height()
            cr.set_source_rgb(.08,.1,.11);cr.paint()
            for part,left,span in segments(w.get_allocated_width()):
                tone=state(part['path'])
                base,ink={'picked':((.54,.41,.24),(.89,.73,.46)),
                          'available':((.21,.34,.30),(.47,.73,.57)),
                          'neutral':((.20,.22,.22),(.40,.42,.42))}[tone]
                cr.set_source_rgb(*base);cr.rectangle(left,1,max(0,span-1),height-2);cr.fill()
                if part['usage']:
                    used,total=part['usage']
                    cr.set_source_rgb(*ink);cr.rectangle(left,1,max(0,span-1)*used/total,height-2);cr.fill()
            return False
        def hit(w,event):
            if event.button!=1:return False
            for part,left,span in segments(w.get_allocated_width()):
                if left<=event.x<left+span:
                    plan=disk_plan or by_path.get(part['path'])
                    if plan:choose(plan)
                    return bool(plan)
            return False
        strip.connect('draw',draw)
        if impact is None:
            strip.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
            strip.connect('button-press-event',hit)
        card.add(strip)

    def volume(node,depth=0):
        group=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
        group.set_margin_start(10*min(depth,3))
        key=node['path']
        usage=node['usage']
        title=node['name']+' · '+(node.get('fstype') or tr('Filesystem non rilevato'))
        if '/' in (node.get('mountpoints') or []):title+=' · /'
        if impact and key in impact:title+=' · '+tr(impact[key])
        line=Gtk.Box(spacing=5)
        line.pack_start(label(title,'partition-name'),True,True,0)
        line.pack_end(label(capacity(node['size']),'partition-info'),False,False,0)
        group.add(line)
        if usage:
            used,total=usage
            bar=Gtk.ProgressBar()
            bar.get_style_context().add_class('usage')
            bar.set_fraction(used/total)
            group.add(bar)
            note=tr('{used} occupati ({percent}%)').format(used=capacity(used),percent=round(100*used/total))
        else:note=tr('Utilizzo non disponibile')
        group.add(label(note,'partition-info'))
        card.add(item(group,disk_plan or by_path.get(key),key,key))
        for child in node.get('children',[]):volume(child,depth+1)
    for part in parts or [disk]:volume(part)
    return card


def layout_card(backend,layout):
    box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10)
    box.get_style_context().add_class('drive')
    box.add(label('Disco dopo l’installazione','eyebrow'))
    box.add(label(layout['model'],'destination'))
    box.add(label(f"{layout['disk']}  ·  GPT  ·  {capacity(layout['size'])}",'partition-info'))
    colors=['#cdac72','#71b794','#83a9bf','#b2869c','#be926c','#97aaa2']
    def color(part,index):
        if part['role']=='EFI':return colors[0]
        if part['role']=='PepisOs':return colors[1]
        return colors[2+index%4]
    bar=Gtk.DrawingArea()
    bar.set_size_request(-1,34)
    def draw(widget,cr):
        width=widget.get_allocated_width()
        cr.set_source_rgb(.075,.10,.10)
        cr.paint()
        for index,part in enumerate(layout['parts']):
            ink=Gdk.RGBA();ink.parse(color(part,index))
            cr.set_source_rgba(ink.red,ink.green,ink.blue,1)
            x=width*part['start']/layout['size']
            span=width*part['size']/layout['size']
            cr.rectangle(x,2,max(1,span-1),widget.get_allocated_height()-4)
            cr.fill()
        return False
    bar.connect('draw',draw)
    box.add(bar)
    for index,part in enumerate(layout['parts']):
        line=Gtk.Box(spacing=8)
        dot=Gtk.Label()
        dot.set_markup('<span foreground="'+color(part,index)+'">●</span>')
        line.add(dot)
        line.pack_start(label(backend.partition_title(part),'partition-name'),True,True,0)
        line.add(label(backend.partition_size(layout,part),'figure'))
        box.add(line)
    return box


class InstallerWindow(Gtk.Window):
    def __init__(self, backend):
        super().__init__(title='PepisOs · Installatore')
        self.backend=backend
        self.content=dict.fromkeys(backend.OPTION_LABELS,False)
        self.boot=backend.default_boot('disk')
        self.notice_timer=0
        self.final_disk=None
        self.confirm_layer=None
        self.inspection=None
        self.inspected_key=None
        self.prefer_fallback=True
        self.syncing_boot=False
        self.overview=None
        self.overview_busy=False
        self.disk_box=None
        self.copy_options={}
        self.mode='disk'
        self.plan=None
        self.allocation=None
        self.page=''
        self.last_message=None
        self.targets=[]
        self.fullscreen()
        self.connect('destroy',lambda *_: Gtk.main_quit())
        self.connect('key-press-event',self.keypress)
        self.layout=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
        self.layout.set_border_width(16)
        self.overlay=Gtk.Overlay()
        self.add(self.overlay)
        self.overlay.add(self.layout)
        self.notice=Gtk.Button()
        self.notice.get_style_context().add_class('notice')
        self.notice.set_halign(Gtk.Align.CENTER)
        self.notice.set_valign(Gtk.Align.START)
        self.notice.set_margin_top(12)
        self.notice_text=label()
        self.notice_text.set_max_width_chars(55)
        self.notice.add(self.notice_text)
        self.notice_text.show()
        self.notice.set_no_show_all(True)
        self.notice.connect('clicked',lambda *_:self.dismiss_notice())
        self.overlay.add_overlay(self.notice)
        self.overlay.set_overlay_pass_through(self.notice,True)
        self.notice.set_can_focus(False)
        self.clicks=Gtk.GestureMultiPress.new(self)
        self.clicks.set_button(0)
        self.clicks.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.clicks.connect('pressed',lambda *_:self.dismiss_notice())
        self.connect('destroy',lambda *_:self.dismiss_notice())
        self.layout.pack_start(label('Installatore','title'),False,False,0)
        self.panel=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
        self.panel.get_style_context().add_class('plate')
        self.layout.pack_start(self.panel,True,True,0)
        self.footer=Gtk.Box(spacing=10)
        self.layout.pack_end(self.footer,False,False,0)
        if backend.active('pepisos-clone'):
            self.progress()
        else:
            self.refresh()

    def keypress(self,window,event):
        if event.keyval==Gdk.KEY_Escape:
            if self.confirm_layer:self.close_prompt()
            elif self.page=='confirm':self.back_from_confirm()
            elif self.page=='data':self.select(self.mode)
            elif self.page!='progress': self.destroy()
            return True
        return False

    def reset(self,page,title):
        self.dismiss_notice()
        self.page=page
        self.disk_box=None
        for box in (self.panel,self.footer):
            for widget in box.get_children():
                widget.destroy()
        if title: self.panel.pack_start(section(tr(title)),False,False,0)

    def button(self,box,title,action,end=False):
        item=Gtk.Button.new_with_label(tr(title))
        item.connect('clicked',lambda *_:action())
        if end: box.pack_end(item,False,False,0)
        else: box.pack_start(item,False,False,0)
        return item

    def scan(self):
        try:
            self.copy_options=self.backend.content_options()
            for key in self.content:
                if key not in self.copy_options:self.content[key]=False
            scan={'upgrade':self.backend.update_choices,'resize':self.backend.resize_choices}.get(self.mode,self.backend.choices)
            self.targets=scan(dict.fromkeys(self.backend.OPTION_LABELS,False))
        except (OSError,ValueError,subprocess.CalledProcessError) as exc:
            self.result('Lettura dei dischi non riuscita. '+str(exc),retry=True)
            return
        self.select(self.mode)

    def refresh(self):
        if not self.overview_busy:
            self.overview_busy=True
            self.overview=None
            def load():
                try: result=self.backend.disk_overview()
                except (OSError,ValueError,subprocess.SubprocessError): result=False
                GLib.idle_add(self.overview_ready,result)
            threading.Thread(target=load,daemon=True).start()
        self.scan()

    def overview_ready(self,result):
        self.overview=result
        self.overview_busy=False
        if self.page=='data':self.show_impact()
        else:self.show_disks()
        return False

    def show_disks(self):
        if self.disk_box is None:return
        for child in self.disk_box.get_children():child.destroy()
        represented=set()
        if self.overview:
            eligible={p['disk'] for p in self.candidates}
            for disk in sorted(self.overview,key=lambda d:d['path'] not in eligible):
                self.disk_box.add(disk_card(disk,self.candidates,self.plan,self.choose))
                represented.add(disk['path'])
                represented.update(n['path'] for n in disk.get('children',[]))
        else:
            message = 'Lettura dei dischi…' if self.overview is None else (
                'Inventario non disponibile' if self.overview is False else 'Nessun disco rilevato')
            self.disk_box.add(label(message,'muted'))
        # Candidates are authoritative even if the separate inventory missed a device.
        for plan in self.candidates:
            path=target_path(plan)
            if path not in represented:
                btn=self.button(self.disk_box,path,lambda p=plan:self.choose(p))
                if self.plan and path==target_path(self.plan):btn.get_style_context().add_class('primary')
                represented.add(path)
        self.disk_box.show_all()

    def dismiss_notice(self):
        if self.notice_timer:
            GLib.source_remove(self.notice_timer)
            self.notice_timer=0
        self.notice.hide()

    def show_notice(self,text):
        self.dismiss_notice()
        self.notice_text.set_text(tr(text))
        self.notice.show()
        def expire():
            self.notice_timer=0
            self.notice.hide()
            return False
        self.notice_timer=GLib.timeout_add(20000,expire)

    def sync_fallback(self,announce=False):
        if self.mode not in ('part','resize'):return
        plan=self.plan
        key=(plan['disk'],plan['identity'][1],plan['efi_id']) if plan else None
        inspection=self.backend.inspect_portable(plan) if plan else None
        if key!=self.inspected_key or inspection!=self.inspection:
            self.prefer_fallback=bool(inspection and inspection[0] in self.backend.FREE_PORTABLE)
        self.inspected_key=key
        self.inspection=inspection
        self.render_fallback()
        if announce and inspection:
            self.show_notice(self.backend.portable_message(plan,inspection))

    def render_fallback(self):
        available=bool(self.inspection and self.inspection[0]!='unknown' and self.boot['loader'])
        self.boot['fallback']=available and self.prefer_fallback
        self.boot.pop('replace_sha256',None)
        if self.boot['fallback'] and self.inspection[0]=='taken':
            self.boot['replace_sha256']=self.inspection[2]
        self.syncing_boot=True
        try:
            self.fallback.set_sensitive(available)
            self.fallback.set_active(self.boot['fallback'])
        finally:self.syncing_boot=False
        message=(self.backend.portable_message(self.plan,self.inspection)
                 if self.plan and self.inspection else self.backend.PORTABLE_INTRO)
        self.fallback.set_tooltip_text(tr(message))

    def switch(self,mode):
        self.dismiss_notice()
        self.boot=self.backend.default_boot(mode)
        self.inspection=self.inspected_key=None
        self.prefer_fallback=True
        self.mode=mode
        self.plan=None
        self.allocation=None
        self.scan()

    def select(self,mode):
        self.mode=mode
        self.candidates=[p for p in self.targets if mode in ('resize','upgrade') or bool(p.get('root'))==(mode=='part')]
        self.plan=next((p for p in self.candidates if same_plan(self.plan,p)),None)
        self.reset('select',None)
        split=Gtk.Box(spacing=16)
        self.panel.pack_start(split,True,True,0)
        def pane():
            scroll=Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
            body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8)
            body.set_margin_end(4)
            scroll.add(body)
            split.pack_start(scroll,True,True,0)
            return body

        split.set_homogeneous(True)
        left=pane()
        right=pane()
        left.add(section(tr('Destinazione')))
        right.add(section(tr('Dischi rilevati')))
        self.disk_box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10)
        right.add(self.disk_box)
        self.show_disks()
        # Stack narrow portrait displays; each pane remains scrollable.
        split.connect('size-allocate',lambda box,r: box.set_orientation(
            Gtk.Orientation.VERTICAL if r.width<660 else Gtk.Orientation.HORIZONTAL))
        modes=Gtk.Grid(column_homogeneous=True,column_spacing=10)
        modes.set_hexpand(True)
        monitor=self.get_display().get_monitor_at_window(self.get_window()) if self.get_window() else self.get_display().get_monitor(0)
        if monitor and monitor.get_geometry().width<960:
            modes.get_style_context().add_class('compact')
        tiles=[]
        left.add(modes)
        for index,(value,(title,short)) in enumerate(MODES.items()):
            item=Gtk.ToggleButton()
            item.set_hexpand(True)
            item.get_style_context().add_class('mode-tile')
            face=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
            face.set_valign(Gtk.Align.CENTER)
            icon=glyph(value,40)
            face.add(icon)
            tiles.append((item,icon))
            caption=label(short)
            caption.set_xalign(.5)
            face.add(caption)
            item.add(face)
            item.set_tooltip_text(tr(title))
            item.get_accessible().set_name(tr(title))
            item.set_active(value==mode)
            item.connect('clicked',lambda w,v=value:self.switch(v) if self.mode!=v else w.set_active(True))
            modes.attach(item,index,0,1,1)
        def fit_tiles(grid,rect):
            size=max(1,(rect.width-3*grid.get_column_spacing())//4)
            if tiles[0][0].get_size_request()[1]!=size:
                GLib.idle_add(resize_tiles,grid,size)

        def resize_tiles(grid,size):
            if not grid.get_parent():return False
            context=grid.get_style_context()
            if size<98:context.add_class('compact')
            else:context.remove_class('compact')
            for item,icon in tiles:
                if item.get_size_request()[1]!=size:item.set_size_request(-1,size)
                icon_size=max(32,min(72,int(size*.44)))
                if icon.get_size_request()[0]!=icon_size:icon.set_size_request(icon_size,icon_size)
            return False
        modes.connect('size-allocate',fit_tiles)
        self.options={}
        left.add(section(tr('Sistema e avvio')))
        row,_=option('PepisOs',True,False)
        left.add(row)
        row,self.loader=option(self.backend.LOADER_LABEL,self.boot['loader'],mode!='disk',
                               lambda w,_:self.change_boot('loader',w.get_active()))
        left.add(row)
        row,self.fallback=option(self.backend.FALLBACK_LABEL,self.boot['fallback'],mode!='disk' and self.boot['loader'],
                                 lambda w,_:self.change_boot('fallback',w.get_active()))
        self.fallback.set_tooltip_text(tr('Crea EFI/BOOT soltanto se la cartella è assente.') if mode!='disk' else tr('Nuova EFI con GRUB e avvio UEFI standard (BOOTX64.EFI).'))
        self.sync_fallback()
        left.add(row)
        self.preview=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=7)
        self.preview.set_can_focus(True)
        self.preview.get_style_context().add_class('preview')
        left.add(self.preview)
        self.show_preview()
        self.button(self.footer,'Esci',self.destroy)
        self.button(self.footer,'Aggiorna',self.refresh)
        if mode=='resize' and self.backend.resize_packages_missing():
            self.button(self.footer,'Installa strumenti FAT e NTFS',self.packages)
        self.proceed=self.button(self.footer,'Riepilogo' if mode=='upgrade' else 'Avanti',self.confirm if mode=='upgrade' else self.data_page,end=True)
        self.proceed.set_sensitive(self.plan is not None)
        self.show_all()

    def choose(self,plan):
        if self.page!='select' or plan not in self.candidates:return
        self.plan=plan
        self.sync_fallback(announce=True)
        if self.mode=='resize':
            self.allocation=max(plan['minimum'], min(plan['maximum'], self.allocation or plan['minimum']))
        self.show_disks()
        self.show_preview()
        self.proceed.set_sensitive(True)
        self.preview.grab_focus()
        left_scroll=self.preview.get_ancestor(Gtk.ScrolledWindow)
        def reveal():
            if self.page=='select' and self.preview.get_ancestor(Gtk.ScrolledWindow)==left_scroll:
                scroll=left_scroll.get_vadjustment()
                scroll.set_value(max(scroll.get_lower(),scroll.get_upper()-scroll.get_page_size()))
            return False
        GLib.idle_add(reveal)

    def show_preview(self):
        for child in self.preview.get_children():child.destroy()
        plan=self.plan
        if self.mode=='upgrade':
            eligible=bool(plan and plan.get('efi'))
            self.loader.set_sensitive(eligible)
            if not eligible and self.loader.get_active():
                self.loader.set_active(False)
                return
        heading=Gtk.Box(spacing=8)
        heading.pack_start(label('Anteprima destinazione','eyebrow'),True,True,0)
        heading.pack_end(label(MODES[self.mode][1],'tag'),False,False,0)
        self.preview.add(heading)
        if plan is None:
            hint=('Seleziona una destinazione evidenziata nella mappa.' if self.candidates
                  else 'Nessuna destinazione disponibile in questa modalità.')
            self.preview.add(label(hint,'muted'))
        else:
            line=Gtk.Box(spacing=8)
            line.add(glyph(self.mode,36))
            line.pack_start(label(target_path(plan),'destination'),True,True,0)
            line.add(label(capacity(plan['size']),'figure'))
            self.preview.add(line)
            self.preview.add(label(plan['model']+' · GPT','partition-info'))
            self.preview.add(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
            self.preview.add(label({
                'disk':'Cancella il disco e crea EFI e PepisOs su una nuova GPT.',
                'part':'Formatta la partizione scelta in ext4 e conserva le altre.',
                'resize':'Riduce la partizione e crea spazio per PepisOs accanto ai dati.',
                'upgrade':'Aggiorna PepisOs conservando partizioni e dati personali.',
            }[self.mode]))
            if self.mode not in ('part','resize'):
                self.preview.add(label(self.backend.boot_detail(plan,self.boot),'partition-info'))
            if self.mode=='upgrade' and not plan.get('efi'):
                self.preview.add(label('EFI di questa installazione non disponibile.','muted'))
            if plan.get('efi') and self.boot['loader']:
                variants=[p for p in self.candidates if target_path(p)==target_path(plan)]
                if len(variants)>1:
                    row=Gtk.Box(spacing=8);row.add(label('EFI'))
                    options=Gtk.ComboBoxText()
                    for index,p in enumerate(variants):options.append_text(p['efi'])
                    options.set_active(variants.index(plan))
                    options.connect('changed',lambda w:self.choose(variants[w.get_active()]) if w.get_active()>=0 else None)
                    row.add(options);self.preview.add(row)

            if self.mode=='upgrade':
                self.preview.add(label('PepisOs · '+str(plan['upgrade'][1]),'partition-info'))
            if self.mode=='resize':
                low,high=plan['minimum'],plan['maximum']
                self.allocation=max(low,min(high,self.allocation or low))
                readout=Gtk.Box(spacing=8)
                readout.pack_start(label('Spazio per PepisOs'),True,True,0)
                amount=label('','figure')
                readout.add(amount);self.preview.add(readout)
                allocation=allocation_bar()
                retained=label('','partition-info')
                def update(value):
                    self.allocation=int(round(value))
                    amount.set_text(f'{self.allocation} GiB')
                    aligned_end=plan['end']*plan['sector']//(2**20)*(2**20)
                    remain=aligned_end-plan['start']*plan['sector']-self.allocation*(2**30)
                    allocation.set_value(self.allocation*(2**30)/(remain+self.allocation*(2**30)))
                    retained.set_text(tr('Partizione esistente')+' · '+capacity(remain))
                if low<high:
                    scale=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,low,high,1)
                    scale.set_digits(0);scale.set_round_digits(0);scale.set_draw_value(False)
                    scale.set_value(self.allocation)
                    scale.get_accessible().set_name(tr('Spazio per PepisOs'))
                    scale.connect('value-changed',lambda w:update(w.get_value()))
                    self.preview.add(scale)
                    limits=Gtk.Box()
                    limits.pack_start(label(f'{low} GiB','partition-info'),True,True,0)
                    limits.pack_end(label(f'{high} GiB','partition-info'),False,False,0)
                    self.preview.add(limits)
                update(self.allocation)
                self.preview.add(allocation)
                self.preview.add(retained)
        self.preview.show_all()

    def packages(self):
        self.reset('packages','Installazione strumenti FAT e NTFS')
        self.show_all()
        def install():
            try:self.backend.install_resize_packages()
            except (OSError,subprocess.CalledProcessError) as exc:
                GLib.idle_add(self.result,str(exc),True)
                return
            GLib.idle_add(self.scan)
        threading.Thread(target=install,daemon=True).start()

    def change_boot(self,key,value):
        if self.syncing_boot:return
        self.boot[key]=value
        if self.mode in ('part','resize'):
            if key=='fallback':self.prefer_fallback=value
            self.render_fallback()
            if key=='loader' and not value:self.show_notice(self.backend.BOOT_WARNING)
            self.show_preview()
            return
        if key=='loader':
            self.fallback.set_sensitive(value and self.mode!='disk')
            if not value:
                self.fallback.set_active(False)
                text=('Il bootloader già presente resta in uso.' if self.mode=='upgrade' else self.backend.BOOT_WARNING)
                self.show_notice(text)
            else:self.dismiss_notice()
        self.show_preview()

    def show_impact(self):
        for child in self.impact_box.get_children():child.destroy()
        plan=self.plan
        disk=next((d for d in self.overview or [] if d['path']==plan['disk']),None)
        if disk:
            if self.mode=='disk':
                def nodes(d):
                    yield d
                    for part in d.get('children',[]):yield from nodes(part)
                impact={part['path']:'Sostituita' for part in nodes(disk)}
            else:
                impact={plan['root']:'Ridimensionata' if self.mode=='resize' else 'Formattata'}
                if self.boot['loader']:impact[plan['efi']]='Bootloader EFI'
            self.impact_box.add(disk_card(disk,[],plan,None,impact))
            if self.mode=='resize':
                self.impact_box.add(label(tr('Nuova partizione PepisOs')+f' · {self.allocation} GiB','figure'))
            elif self.mode=='disk':
                self.impact_box.add(label('EFI · 512 MiB   /   PepisOs · '+capacity(plan['size']-513*2**20),'figure'))
        else:
            self.impact_box.add(label('Lettura dei dischi…' if self.overview is None else 'Inventario non disponibile','muted'))
        self.impact_box.show_all()

    def data_page(self):
        if not self.plan:return
        self.reset('data','Dati da copiare')
        self.copy_options=self.backend.content_options()
        for key in self.content:
            if key not in self.copy_options:self.content[key]=False
        split=Gtk.Box(spacing=16)
        split.set_homogeneous(True)
        split.connect('size-allocate',lambda box,r:box.set_orientation(
            Gtk.Orientation.VERTICAL if r.width<660 else Gtk.Orientation.HORIZONTAL))
        self.panel.pack_start(split,True,True,0)
        scroll=Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
        body.set_border_width(12)
        body.set_valign(Gtk.Align.START)
        body.get_style_context().add_class('drive')
        scroll.add(body)
        split.pack_start(scroll,True,True,0)
        map_scroll=Gtk.ScrolledWindow()
        map_scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        self.impact_box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8)
        map_scroll.add(self.impact_box)
        split.pack_start(map_scroll,True,True,0)
        self.show_impact()
        body.add(label(tr(MODES[self.mode][0])+' · '+target_path(self.plan),'destination'))
        self.options={}
        for key,title in self.copy_options.items():
            row,control=option(title,self.content[key],True,lambda w,_,k=key:self.change_content(w,k))
            self.options[key]=control
            body.add(row)
        if not self.copy_options:body.add(label('Nessun dato facoltativo da copiare.','muted'))
        self.data_status=label('','error')
        body.add(self.data_status)
        self.use_min=self.button(body,'Usa lo spazio minimo richiesto',self.accept_minimum)
        self.use_min.set_no_show_all(True)
        self.button(self.footer,'Indietro',lambda:self.select(self.mode))
        self.button(self.footer,'Riepilogo',self.check_data,end=True)
        self.show_all()

    def change_content(self,button,key):
        self.content[key]=button.get_active()
        self.data_status.set_text('')
        self.use_min.hide()

    def check_data(self):
        try:
            candidate=self.backend.destination_with_content(self.plan,self.content)
        except (OSError,ValueError,subprocess.CalledProcessError) as exc:
            self.data_status.set_text(tr(str(exc)))
            return
        self.plan=candidate
        if self.mode=='resize' and not candidate['minimum']<=self.allocation<=candidate['maximum']:
            self.data_status.set_text(tr('Spazio disponibile per questi dati')+
                                     f" · {candidate['minimum']}–{candidate['maximum']} GiB")
            self.use_min.show()
            return
        self.confirm()

    def accept_minimum(self):
        self.allocation=self.plan['minimum']
        self.check_data()

    def back_from_confirm(self):
        if self.mode=='upgrade':self.select(self.mode)
        else:self.data_page()

    def two_columns(self):
        columns=Gtk.Box(spacing=16)
        columns.set_homogeneous(True)
        self.panel.pack_start(columns,True,True,0)
        panes=[]
        for _ in range(2):
            scroll=Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
            side=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10)
            side.set_valign(Gtk.Align.START)
            scroll.add(side)
            columns.pack_start(scroll,True,True,0)
            panes.append(side)
        return panes

    def confirm(self):
        if self.plan is None:return
        if self.mode=='resize':
            self.plan=self.backend.resize_selected(self.plan,self.allocation)
        try:self.final_disk=self.backend.final_layout(self.plan)
        except (OSError,ValueError,subprocess.CalledProcessError) as exc:
            self.result(str(exc),retry=True)
            return
        self.reset('confirm','Riepilogo installazione')
        left,right=self.two_columns()
        left.add(label(self.backend.operation_text(self.plan),'card-title'))
        left.add(label(self.backend.boot_detail(self.plan,self.boot),'partition-info'))
        if self.mode!='upgrade' and self.copy_options:
            card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6)
            card.get_style_context().add_class('drive')
            card.add(label('Dati da copiare','eyebrow'))
            for key,title in self.copy_options.items():
                selected=self.content[key]
                row=Gtk.Box(spacing=9)
                row.add(label('✓' if selected else '−','status' if selected else 'muted'))
                caption=label('',None if selected else 'muted')
                text=GLib.markup_escape_text(tr(title))
                caption.set_markup(text if selected else '<s>'+text+'</s>')
                row.add(caption)
                card.add(row)
            left.add(card)
        right.add(layout_card(self.backend,self.final_disk))
        back=self.button(self.footer,'Indietro',self.back_from_confirm)
        self.install_button=self.button(self.footer,'Conferma aggiornamento' if self.mode=='upgrade' else 'Conferma e installa',self.ask_submit,end=True)
        self.show_all()
        back.grab_focus()

    def ask_submit(self):
        if self.confirm_layer:return
        shade=Gtk.EventBox()
        shade.get_style_context().add_class('modal-shade')
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)
        box.get_style_context().add_class('drive')
        box.set_border_width(18)
        shade.add(box)
        box.add(section(tr('Avviare l’operazione?')))
        note=label(self.backend.operation_text(self.plan))
        note.set_max_width_chars(46)
        box.add(note)
        buttons=Gtk.Box(spacing=12)
        box.add(buttons)
        cancel=self.button(buttons,'Annulla',self.close_prompt)
        self.button(buttons,'Avvia aggiornamento' if self.mode=='upgrade' else 'Avvia installazione',self.submit)
        self.confirm_layer=shade
        self.layout.set_sensitive(False)
        self.overlay.add_overlay(shade)
        shade.show_all()
        cancel.grab_focus()

    def close_prompt(self):
        self.confirm_layer.destroy()
        self.confirm_layer=None
        self.layout.set_sensitive(True)
        self.install_button.grab_focus()

    def submit(self):
        if not self.confirm_layer:return
        self.close_prompt()
        try:
            self.backend.start_copy(self.plan,self.content,self.boot,self.final_disk)
        except (OSError,ValueError,subprocess.CalledProcessError) as exc:
            self.result(str(exc),retry=True)
            return
        self.progress()

    def progress(self):
        self.reset('progress','Installazione in corso')
        left,right=self.two_columns()
        self.progress_map=right
        if self.final_disk is None:
            try:self.final_disk=json.loads(self.backend.read_job_file('layout.json'))
            except ValueError:pass
        if self.final_disk:right.add(layout_card(self.backend,self.final_disk))
        else:right.add(label('Inventario non disponibile','muted'))
        self.message=label('Preparazione…','card-title')
        self.bar=Gtk.ProgressBar()
        self.history=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5)
        self.last_steps=None
        left.add(self.message)
        left.add(self.bar)
        left.add(self.history)
        self.show_all()
        if self.tick():GLib.timeout_add(800,self.tick)

    def tick(self):
        if not self.backend.active('pepisos-clone'):
            message=self.backend.read_job_file('status')
            self.result(message,success=self.backend.read_job_file('success')=='1')
            return False
        try:layout=json.loads(self.backend.read_job_file('layout.json'))
        except ValueError:layout=None
        if layout and layout!=self.final_disk:
            self.final_disk=layout
            for child in self.progress_map.get_children():child.destroy()
            self.progress_map.add(layout_card(self.backend,layout))
            self.progress_map.show_all()
        message=self.backend.read_job_file('status') or 'Preparazione…'
        match=re.search(r'(\d+)%$',message)
        self.message.set_text(tr('Copia dei dati') if match else tr(message))
        self.bar.set_show_text(bool(match))
        if match:
            self.bar.set_fraction(min(100,int(match[1]))/100)
            self.bar.set_text(match[1]+'%')
        else:self.bar.pulse()
        steps=self.backend.read_job_file('steps').splitlines()[:-1]
        if steps!=self.last_steps:
            self.last_steps=steps
            for child in self.history.get_children():child.destroy()
            for step in reversed(steps):self.history.add(label('✓  '+tr(step),'muted'))
            self.history.show_all()
        return True

    def reboot(self):
        try:self.backend.reboot()
        except (OSError,subprocess.CalledProcessError) as exc:self.result(str(exc))

    def result(self,message,retry=False,success=False):
        self.reset('result','Esito')
        self.panel.pack_start(label(message),False,False,10)
        if success:
            self.panel.add(label('Riavviare il computer o continuare con il sistema in uso?'))
            self.button(self.footer,'Riavvia',self.reboot,end=True)
        stay=self.button(self.footer,'Continua a usare PepisOs' if success else 'Torna alla console',self.destroy)
        if retry:self.button(self.footer,'Aggiorna destinazioni',self.refresh,end=True)
        self.show_all()
        stay.grab_focus()


def open_window(backend):
    Gtk.init([])
    install()
    css=Gtk.CssProvider()
    css.load_from_data(STYLE)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    window=InstallerWindow(backend)
    window.show_all()
    Gtk.main()
