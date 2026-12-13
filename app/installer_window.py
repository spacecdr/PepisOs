"""Full-screen Wayland destination picker for the PepisOs console."""
from language import tr
import re
import subprocess

import gi
gi.require_version('Gtk','3.0')
gi.require_version('Gdk','3.0')
from gi.repository import Gdk, GLib, Gtk

STYLE = b"""
window {background: #101719; color: #f3e7ce;}
.frame {background: #192326; border: 2px solid #9b613d; border-radius: 14px; padding: 18px 22px;}
.title {font-family: Steamwreck, serif; font-size: 46px; color: #e8c788;
        text-shadow: 1px 2px #61412c, 2px 4px #100b08;}
.heading {font-family: Steamwreck, serif; font-size: 30px; color: #e8c788;}
label {color: #f3e7ce; font: 17px sans-serif;}
.muted {color: #c1bba8; font-size: 15px;}
.error {color: #ffb299;}
button {background: #101719; color: #e8c788; border: 2px solid #966748;
        border-radius: 6px; padding: 8px 15px; font-size: 16px;}
button:focus, button:hover {border-color: #e8c788; background: #2f322a;}
button:disabled {color: #aea591; border-color: #55554a;}
list, list row {background: #162022;}
list row {padding: 8px; border: 2px solid transparent;}
list row:selected {background: #34372d; border-color: #ba9456;}
list row:focus {border-color: #e8c788;}
progressbar trough {min-height: 15px; background: #0c1112; border-radius: 5px;}
progressbar progress {min-height: 15px; background: #ba9456; border-radius: 5px;}
"""


def label(text='', style=None):
    item=Gtk.Label(label=tr(text), xalign=0)
    item.set_line_wrap(True)
    if style:
        item.get_style_context().add_class(style)
    return item


class InstallerWindow(Gtk.Window):
    def __init__(self, backend):
        super().__init__(title='PepisOs · Installatore')
        self.backend=backend
        self.content=dict.fromkeys(backend.OPTION_LABELS,True)
        self.copy_options={}
        self.mode='disk'
        self.plan=None
        self.page=''
        self.last_message=None
        self.targets=[]
        self.fullscreen()
        self.connect('destroy',lambda *_: Gtk.main_quit())
        self.connect('key-press-event',self.keypress)
        self.layout=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
        self.layout.set_border_width(24)
        self.add(self.layout)
        self.layout.pack_start(label('PepisOs  /  Installatore','title'),False,False,0)
        self.panel=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
        self.panel.get_style_context().add_class('frame')
        self.layout.pack_start(self.panel,True,True,0)
        self.footer=Gtk.Box(spacing=10)
        self.layout.pack_end(self.footer,False,False,0)
        if backend.active('pepisos-clone'):
            self.progress()
        else:
            self.scan()

    def keypress(self,window,event):
        if event.keyval==Gdk.KEY_Escape:
            if self.page=='confirm': self.select(self.mode)
            elif self.page!='progress': self.destroy()
            return True
        return False

    def reset(self,page,title):
        self.page=page
        for box in (self.panel,self.footer):
            for widget in box.get_children():
                widget.destroy()
        self.panel.pack_start(label(title,'heading'),False,False,0)

    def button(self,box,title,action,end=False):
        item=Gtk.Button.new_with_label(tr(title))
        item.connect('clicked',lambda *_:action())
        if end: box.pack_end(item,False,False,0)
        else: box.pack_start(item,False,False,0)
        return item

    def scan(self):
        try:
            self.copy_options=self.backend.content_options()
            if 'artcraft' not in self.copy_options:self.content['artcraft']=False
            scan={'upgrade':self.backend.update_choices,'resize':self.backend.resize_choices}.get(self.mode,self.backend.choices)
            self.targets=scan(self.content)
        except (OSError,ValueError,subprocess.CalledProcessError) as exc:
            self.result('Lettura dei dischi non riuscita. '+str(exc),retry=True)
            return
        self.select(self.mode)

    def switch(self,mode):
        self.mode=mode
        self.scan()

    def select(self,mode):
        self.mode=mode
        self.plan=None
        self.reset('select','Destinazione')
        modes=Gtk.Box(spacing=8)
        self.panel.pack_start(modes,False,False,0)
        previous=None
        for value,text in [('disk','Disco intero'),('part','Singola partizione'),('resize','Riduci e affianca'),('upgrade','Aggiorna PepisOs')]:
            radio=Gtk.RadioButton.new_with_label_from_widget(previous,tr(text))
            previous=radio
            radio.set_active(value==mode)
            radio.connect('toggled',lambda w,v=value: self.switch(v) if w.get_active() and self.mode!=v else None)
            modes.pack_start(radio,False,False,0)
        self.options={}
        options=Gtk.Grid(column_spacing=16,row_spacing=4)
        self.panel.pack_start(options,False,False,0)
        for index,(key,text) in enumerate(self.copy_options.items() if mode!='upgrade' else []):
            check=Gtk.CheckButton.new_with_label(tr(text))
            check.set_active(self.content[key])
            check.connect('toggled',self.change_content,key)
            self.options[key]=check
            options.attach(check,index%2,index//2,1,1)
        candidates=self.targets if mode in ('upgrade','resize') else [p for p in self.targets if bool(p['root'])==(mode=='part')]
        hint=('Il disco selezionato verrà cancellato e ripartizionato.'
              if mode=='disk' else
              'Serve una partizione dati e una EFI FAT sullo stesso disco, entrambe smontate. '
              'Verrà formattata la partizione dati scelta.')
        if mode=='resize':hint=self.backend.RESIZE_HINT
        if mode=='upgrade':hint='Seleziona un’installazione PepisOs da aggiornare conservando i dati.'
        self.panel.pack_start(label(hint,'muted'),False,False,0)
        self.button(self.footer,'Esci',self.destroy)
        self.button(self.footer,'Aggiorna',self.scan)
        if mode=='resize' and self.backend.resize_packages_missing():
            self.button(self.footer,'Installa strumenti FAT e NTFS',self.packages)
        proceed=self.button(self.footer,'Riepilogo',self.confirm,end=True)
        proceed.set_sensitive(False)
        if not candidates:
            self.panel.pack_start(label('Nessuna destinazione disponibile in questa modalità.'),False,False,12)
        if mode=='resize' and candidates:
            size_box=Gtk.Box(spacing=8)
            size_box.pack_start(label('Spazio per PepisOs (GiB)'),False,False,0)
            self.amount=Gtk.SpinButton.new_with_range(1,2,1)
            size_box.pack_start(self.amount,False,False,0)
            self.panel.pack_start(size_box,False,False,0)
        devices=Gtk.ListBox()
        devices.set_selection_mode(Gtk.SelectionMode.SINGLE)
        devices.set_activate_on_single_click(False)
        for plan in candidates:
            row=Gtk.ListBoxRow()
            row.plan=plan
            row.add(label(self.backend.label(plan)))
            devices.add(row)
        def selected(_,row):
            if self.page!='select':return
            self.plan=row.plan if row else None
            if row and mode=='resize':
                self.amount.set_range(row.plan['minimum'],row.plan['maximum'])
                self.amount.set_value(row.plan['minimum'])
            proceed.set_sensitive(row is not None)
        devices.connect('row-selected',selected)
        devices.connect('row-activated',lambda *_:self.confirm())
        scroll=Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        scroll.add(devices)
        self.panel.pack_start(scroll,True,True,0)
        self.show_all()
        if candidates:
            first=devices.get_row_at_index(0)
            devices.select_row(first)
            first.grab_focus()

    def packages(self):
        import threading
        self.reset('packages','Installazione strumenti FAT e NTFS')
        self.show_all()
        def install():
            try:self.backend.install_resize_packages()
            except (OSError,subprocess.CalledProcessError) as exc:
                GLib.idle_add(self.result,str(exc),True)
                return
            GLib.idle_add(self.scan)
        threading.Thread(target=install,daemon=True).start()

    def change_content(self,button,key):
        self.content[key]=button.get_active()
        self.scan()
        # Keep keyboard focus on the same option after refreshing capacity.
        if self.page=='select' and key in self.options:self.options[key].grab_focus()

    def confirm(self):
        if self.plan is None:return
        if self.mode=='resize':
            self.amount.update()
            self.plan=self.backend.resize_selected(self.plan,self.amount.get_value_as_int())
        self.reset('confirm','Riepilogo installazione')
        scroll=Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        detail=label(self.backend.summary(self.plan,self.content))
        detail.set_valign(Gtk.Align.START)
        scroll.add(detail)
        self.panel.pack_start(scroll,True,True,0)
        back=self.button(self.footer,'Indietro',lambda:self.select(self.mode))
        self.button(self.footer,'Conferma aggiornamento' if self.mode=='upgrade' else 'Conferma e installa',self.submit,end=True)
        self.show_all()
        back.grab_focus()

    def submit(self):
        try:
            self.backend.start_copy(self.plan,self.content)
        except (OSError,ValueError,subprocess.CalledProcessError) as exc:
            self.result(str(exc),retry=True)
            return
        self.progress()

    def progress(self):
        self.reset('progress','Installazione in corso')
        self.last_message=None
        self.message=label()
        self.bar=Gtk.ProgressBar()
        self.panel.pack_start(self.message,False,False,8)
        self.panel.pack_start(self.bar,False,False,0)
        self.show_all()
        if self.tick():
            GLib.timeout_add(800,self.tick)

    def tick(self):
        running=self.backend.active('pepisos-clone')
        try:
            message=self.backend.STATUS.read_text().strip() or 'Preparazione…'
        except FileNotFoundError:
            message='Preparazione…'
        if not running:
            self.result(message)
            return False
        match=re.search(r'(\d+)%$',message)
        if message!=self.last_message:
            self.message.set_text(tr(message))
            if match:self.bar.set_fraction(min(100,int(match[1]))/100)
            self.last_message=message
        if not match:self.bar.pulse()
        return True

    def result(self,message,retry=False):
        self.reset('result','Esito')
        self.panel.pack_start(label(message),False,False,10)
        self.button(self.footer,'Torna alla console',self.destroy)
        if retry:self.button(self.footer,'Aggiorna destinazioni',self.scan,end=True)
        self.show_all()


def open_window(backend):
    Gtk.init([])
    css=Gtk.CssProvider()
    css.load_from_data(STYLE)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    window=InstallerWindow(backend)
    window.show_all()
    Gtk.main()
