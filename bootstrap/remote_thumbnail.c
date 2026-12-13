/* GTK 3 module loaded only by the appliance's private Remmina process.
 * Render the protocol drawing area, never the compositor or login dialog. */
#include <gtk/gtk.h>
#include <glib-unix.h>
#include <glib/gstdio.h>
#include <signal.h>
#include <string.h>
#include <unistd.h>

extern GType remmina_protocol_widget_get_type(void);
extern void remmina_protocol_widget_close_connection(gpointer widget);
static GtkWidget *protocol, *desktop;
static gboolean dirty;
static cairo_surface_t *latest;
static const gchar *preview, *pictures;

static void remember(GtkWidget **slot, GtkWidget *widget)
{
    if (*slot) g_object_remove_weak_pointer(G_OBJECT(*slot), (gpointer *)slot);
    *slot = widget;
    if (widget) g_object_add_weak_pointer(G_OBJECT(widget), (gpointer *)slot);
}

static GtkWidget *drawing_area(GtkWidget *widget)
{
    if (GTK_IS_DRAWING_AREA(widget)) return widget;
    if (!GTK_IS_CONTAINER(widget)) return NULL;
    GList *children = gtk_container_get_children(GTK_CONTAINER(widget));
    GtkWidget *result = NULL;
    for (GList *p = children; p && !result; p = p->next)
        result = drawing_area(GTK_WIDGET(p->data));
    g_list_free(children);
    return result;
}

static cairo_surface_t *frame(gboolean small)
{
    if (!desktop || !gtk_widget_is_drawable(desktop)) return NULL;
    int w = gtk_widget_get_allocated_width(desktop), h = gtk_widget_get_allocated_height(desktop);
    if (w < 2 || h < 2) return NULL;
    double factor = small ? MIN(1., MIN(384./w, 216./h)) : 1.;
    cairo_surface_t *s = cairo_image_surface_create(CAIRO_FORMAT_RGB24, MAX(1,(int)(w*factor)), MAX(1,(int)(h*factor)));
    cairo_t *cr = cairo_create(s);
    cairo_scale(cr, factor, factor);
    gtk_widget_draw(desktop, cr);
    cairo_destroy(cr);
    if (cairo_surface_status(s) == CAIRO_STATUS_SUCCESS) return s;
    cairo_surface_destroy(s);
    return NULL;
}

static gboolean refresh(gpointer unused)
{
    if (preview && dirty && desktop) {
        cairo_surface_t *s = frame(TRUE);
        if (s) {
            if (latest) cairo_surface_destroy(latest);
            latest = s;
            dirty = FALSE;
        }
    }
    return G_SOURCE_CONTINUE;
}

static void save_last(void)
{
    if (!preview || !latest) return;
    gchar *tmp = g_strconcat(preview, ".tmp", NULL);
    if (cairo_surface_write_to_png(latest,tmp) == CAIRO_STATUS_SUCCESS)
        g_rename(tmp,preview);
    g_unlink(tmp);
    g_free(tmp);
}

static GdkFrameClock *clock_source;
static gulong paint_handler;

static void note_paint(GdkFrameClock *clock, gpointer unused)
{
    dirty = TRUE;
}

static void watch_paint(GtkWidget *widget, gpointer unused)
{
    if (clock_source || !gtk_widget_get_mapped(widget)) return;
    clock_source = g_object_ref(gtk_widget_get_frame_clock(widget));
    paint_handler = g_signal_connect(clock_source, "after-paint", G_CALLBACK(note_paint), NULL);
}

static gboolean session_event(GSignalInvocationHint *hint, guint n, const GValue *args, gpointer connecting)
{
    GtkWidget *gp = g_value_get_object(args);
    if (connecting) {
        remember(&protocol,gp);
        remember(&desktop,drawing_area(gp));
        if (desktop && preview) {
            dirty = TRUE;
            g_signal_connect(desktop,"map",G_CALLBACK(watch_paint),NULL);
            watch_paint(desktop,NULL);
        }
    } else if (gp == protocol) {
        save_last();
        if (clock_source) {
            g_signal_handler_disconnect(clock_source,paint_handler);
            g_clear_object(&clock_source);
        }
        remember(&desktop,NULL);
        remember(&protocol,NULL);
    }
    return TRUE;
}

static void screenshot(GtkWidget *button, gpointer unused)
{
    cairo_surface_t *s = frame(FALSE);
    if (!s || !pictures) return;
    GDateTime *now = g_date_time_new_now_local();
    gchar *name = g_date_time_format(now,"Desktop-%Y%m%d-%H%M%S-%f.png");
    gchar *path = g_build_filename(pictures,name,NULL);
    if (g_mkdir_with_parents(pictures,0700)==0 && cairo_surface_write_to_png(s,path)==CAIRO_STATUS_SUCCESS) {
        gtk_widget_set_tooltip_text(GTK_WIDGET(button),path);
        refresh(NULL);
        save_last();
    }
    g_free(path); g_free(name); g_date_time_unref(now);
    cairo_surface_destroy(s);
}

static gboolean close_session(gpointer unused)
{
    dirty = TRUE; refresh(NULL); save_last();
    if (protocol) remmina_protocol_widget_close_connection(protocol);
    else if (g_application_get_default()) g_application_quit(g_application_get_default());
    return G_SOURCE_CONTINUE;
}

/* The activation tab stays in one place. Only physical pointer motion in
 * window coordinates changes visibility, never child enter/leave events. */
typedef struct {
    GtkWidget *overlay, *handle, *buttons;
    guint hide_timer, tracking;
} SessionBar;

static gboolean hide_controls(gpointer data)
{
    SessionBar *bar = data;
    bar->hide_timer = 0;
    gtk_widget_hide(bar->buttons);
    return G_SOURCE_REMOVE;
}

static void cancel_hide(SessionBar *bar)
{
    if (bar->hide_timer) {
        g_source_remove(bar->hide_timer);
        bar->hide_timer = 0;
    }
}

static void reveal(GtkWidget *widget, SessionBar *bar)
{
    cancel_hide(bar);
    gtk_widget_show(bar->buttons);
}

/* Child windows in the remote drawing area can consume GTK motion events.
 * Sample the seat in fullscreen window coordinates, independently of those
 * events. On Wayland a NULL child window still has valid pointer coordinates. */
static gboolean check_pointer(gpointer data)
{
    SessionBar *bar = data;
    GtkWidget *window = gtk_widget_get_toplevel(bar->overlay);
    GdkWindow *surface = gtk_widget_get_window(window);
    if (!surface) return G_SOURCE_CONTINUE;
    GdkSeat *seat = gdk_display_get_default_seat(gtk_widget_get_display(window));
    GdkDevice *pointer = gdk_seat_get_pointer(seat);
    if (!pointer) return G_SOURCE_CONTINUE;
    gint x = -1, y = -1, left, top;
    gdk_window_get_device_position(surface, pointer, &x, &y, NULL);
    gboolean open = gtk_widget_get_visible(bar->buttons);
    GtkWidget *region = open ? bar->overlay : bar->handle;
    if (!gtk_widget_translate_coordinates(region, window, 0, 0, &left, &top))
        return G_SOURCE_CONTINUE;
    if (gtk_window_is_active(GTK_WINDOW(window)) && x >= left && x < left + gtk_widget_get_allocated_width(region)
        && y >= top && y < top + gtk_widget_get_allocated_height(region) + 2)
        reveal(NULL, bar);
    else if (open && !bar->hide_timer)
        bar->hide_timer = g_timeout_add(550, hide_controls, bar);
    return G_SOURCE_CONTINUE;
}

static void free_bar(gpointer data)
{
    SessionBar *bar = data;
    cancel_hide(bar);
    if (bar->tracking) g_source_remove(bar->tracking);
    g_free(bar);
}

static GtkWidget *find_tool(GtkWidget *widget, const gchar *icon)
{
    if (GTK_IS_TOOL_BUTTON(widget) &&
        g_strcmp0(gtk_tool_button_get_icon_name(GTK_TOOL_BUTTON(widget)), icon) == 0)
        return widget;
    if (!GTK_IS_CONTAINER(widget)) return NULL;
    GList *children = gtk_container_get_children(GTK_CONTAINER(widget));
    GtkWidget *result = NULL;
    for (GList *p = children; p && !result; p = p->next)
        result = find_tool(GTK_WIDGET(p->data), icon);
    g_list_free(children);
    return result;
}

typedef enum {
    DIAL, CAMERA, LOCAL_SCREEN, REMOTE_SCREEN, PLUG
} BarIcon;

/* One 24-unit engraving per action. GTK supplies the state-dependent colour
 * and Cairo renders at the output's native scale. */
static gboolean draw_icon(GtkWidget *widget, cairo_t *cr, gpointer data)
{
    BarIcon icon = GPOINTER_TO_INT(data);
    GtkStyleContext *style = gtk_widget_get_style_context(widget);
    GdkRGBA ink;
    gtk_style_context_get_color(style, gtk_style_context_get_state(style), &ink);
    gdk_cairo_set_source_rgba(cr, &ink);
    cairo_translate(cr, (gtk_widget_get_allocated_width(widget)-24)/2.,
                        (gtk_widget_get_allocated_height(widget)-24)/2.);
    cairo_set_line_width(cr, 1.65);
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
    switch (icon) {
    case DIAL:
        cairo_arc(cr,12,12,8,0,2*G_PI); cairo_stroke(cr);
        for (int i=0; i<5; i++) {
            cairo_save(cr); cairo_translate(cr,12,12); cairo_rotate(cr,(i-2)*G_PI/4);
            cairo_move_to(cr,0,-6); cairo_line_to(cr,0,-4.8); cairo_stroke(cr); cairo_restore(cr);
        }
        cairo_move_to(cr,12,12); cairo_line_to(cr,15.2,8.5); cairo_stroke(cr);
        cairo_arc(cr,12,12,1.5,0,2*G_PI); cairo_fill(cr);
        break;
    case CAMERA:
        cairo_move_to(cr,3,8); cairo_line_to(cr,7,8); cairo_line_to(cr,9,5);
        cairo_line_to(cr,15,5); cairo_line_to(cr,17,8); cairo_line_to(cr,21,8);
        cairo_line_to(cr,21,19); cairo_line_to(cr,3,19); cairo_close_path(cr); cairo_stroke(cr);
        cairo_arc(cr,12,13,3.8,0,2*G_PI); cairo_stroke(cr);
        cairo_arc(cr,18.3,10.4,.85,0,2*G_PI); cairo_fill(cr);
        break;
    case LOCAL_SCREEN:
        cairo_rectangle(cr,2.5,4.5,19,13); cairo_stroke(cr);
        cairo_move_to(cr,12,17.5); cairo_line_to(cr,12,20.5);
        cairo_move_to(cr,8,20.5); cairo_line_to(cr,16,20.5);
        cairo_move_to(cr,6,8); cairo_line_to(cr,9,11); cairo_line_to(cr,9,8);
        cairo_move_to(cr,9,11); cairo_line_to(cr,6,11);
        cairo_move_to(cr,18,14); cairo_line_to(cr,15,11); cairo_line_to(cr,18,11);
        cairo_move_to(cr,15,11); cairo_line_to(cr,15,14); cairo_stroke(cr);
        break;
    case REMOTE_SCREEN:
        cairo_rectangle(cr,8,8,8,8); cairo_stroke(cr);
        cairo_move_to(cr,14,10); cairo_line_to(cr,20.5,3.5);
        cairo_line_to(cr,20.5,8); cairo_move_to(cr,20.5,3.5); cairo_line_to(cr,16,3.5);
        cairo_move_to(cr,10,14); cairo_line_to(cr,3.5,20.5);
        cairo_line_to(cr,3.5,16); cairo_move_to(cr,3.5,20.5); cairo_line_to(cr,8,20.5);
        cairo_stroke(cr); break;
    case PLUG:
        cairo_translate(cr,12,12); cairo_rotate(cr,G_PI/4);
        cairo_move_to(cr,-4,-1); cairo_line_to(cr,4,-1);
        cairo_line_to(cr,4,2); cairo_arc(cr,0,2,4,0,G_PI);
        cairo_close_path(cr); cairo_stroke(cr);
        cairo_move_to(cr,-2,-1); cairo_line_to(cr,-2,-5);
        cairo_move_to(cr,2,-1); cairo_line_to(cr,2,-5);
        cairo_move_to(cr,0,6); cairo_line_to(cr,0,10);
        cairo_move_to(cr,-5,-8); cairo_line_to(cr,5,-8); cairo_stroke(cr);
        break;
    }
    return FALSE;
}

static GtkWidget *bar_button(const char *caption, BarIcon icon, gboolean toggle)
{
    GtkWidget *button = toggle ? gtk_toggle_button_new() : gtk_button_new();
    GtkWidget *box = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 5);
    GtkWidget *glyph = gtk_drawing_area_new();
    gtk_style_context_add_class(gtk_widget_get_style_context(glyph), "engraving");
    gtk_widget_set_size_request(glyph,24,24);
    g_signal_connect(glyph,"draw",G_CALLBACK(draw_icon),GINT_TO_POINTER(icon));
    gtk_container_add(GTK_CONTAINER(box),glyph);
    gtk_container_add(GTK_CONTAINER(box),gtk_label_new(caption));
    gtk_container_add(GTK_CONTAINER(button),box);
    atk_object_set_name(gtk_widget_get_accessible(button), caption);
    return button;
}

static void add_scale(GtkWidget *row, GtkWidget *root, const char *caption, BarIcon glyph, const char *icon)
{
    GtkWidget *control = bar_button(caption, glyph, TRUE);
    gtk_box_pack_start(GTK_BOX(row), control, FALSE, FALSE, 0);
    GtkWidget *tool = find_tool(root, icon);
    if (!tool) {
        gtk_widget_set_sensitive(control, FALSE);
        return;
    }
    g_object_bind_property(tool, "sensitive", control, "sensitive", G_BINDING_SYNC_CREATE);
    g_object_bind_property(tool, "active", control, "active", G_BINDING_SYNC_CREATE | G_BINDING_BIDIRECTIONAL);
}

static void disconnect_clicked(GtkButton *button, gpointer unused)
{
    close_session(NULL);
}

static gboolean attach_bar(gpointer data)
{
    GtkWidget *window = data;
    if (!gtk_widget_get_mapped(window) || g_object_get_data(G_OBJECT(window), "pepis-session-bar"))
        return G_SOURCE_REMOVE;
    GtkWidget *root = gtk_bin_get_child(GTK_BIN(window));
    if (!GTK_IS_OVERLAY(root)) return G_SOURCE_REMOVE;
    gboolean en = g_str_has_prefix(g_getenv("LANGUAGE") ? g_getenv("LANGUAGE") : "", "en");
    SessionBar *bar = g_new0(SessionBar, 1);
    bar->overlay = gtk_box_new(GTK_ORIENTATION_VERTICAL, 0);
    gtk_widget_set_name(bar->overlay, "pepis-session-tools");
    gtk_widget_set_halign(bar->overlay, GTK_ALIGN_CENTER);
    gtk_widget_set_valign(bar->overlay, GTK_ALIGN_START);
    bar->handle = bar_button(en ? "Remote desktop  ▾" : "Desktop remoto  ▾", DIAL, FALSE);
    gtk_widget_set_name(bar->handle, "pepis-handle");
    gtk_widget_set_halign(bar->handle, GTK_ALIGN_CENTER);
    gtk_box_pack_start(GTK_BOX(bar->overlay), bar->handle, FALSE, FALSE, 0);
    g_signal_connect(bar->handle, "clicked", G_CALLBACK(reveal), bar);
    bar->buttons = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 4);
    gtk_widget_set_name(bar->buttons, "pepis-brass-rail");
    gtk_box_pack_start(GTK_BOX(bar->overlay), bar->buttons, FALSE, FALSE, 0);
    GtkWidget *shot = bar_button("Screenshot", CAMERA, FALSE);
    g_signal_connect(shot, "clicked", G_CALLBACK(screenshot), NULL);
    gtk_container_add(GTK_CONTAINER(bar->buttons), shot);
    add_scale(bar->buttons, root, en ? "Local scaling" : "Scala locale", LOCAL_SCREEN, "org.remmina.Remmina-scale-symbolic");
    add_scale(bar->buttons, root, en ? "Remote size" : "Risoluzione remota", REMOTE_SCREEN, "org.remmina.Remmina-dynres-symbolic");
    GtkWidget *exit = bar_button(en ? "Disconnect" : "Disconnetti", PLUG, FALSE);
    gtk_widget_set_name(exit, "pepis-disconnect");
    g_signal_connect(exit, "clicked", G_CALLBACK(disconnect_clicked), NULL);
    gtk_container_add(GTK_CONTAINER(bar->buttons), exit);
    GtkCssProvider *css = gtk_css_provider_new();
    gtk_css_provider_load_from_data(css,
        "#pepis-brass-rail {padding:4px 6px;border:1px solid #b28b51;border-radius:4px 4px 8px 8px;"
        "background-image:linear-gradient(to bottom,#4b4133,#192325 32%,#101819);"
        "box-shadow:inset 0 1px #e4c793,inset 0 -2px #584737;}"
        "#pepis-session-tools button {background-image:linear-gradient(to bottom,#344244,#202c2e);"
        "color:#ffeac6;border:1px solid #90744b;border-radius:4px;padding:3px 8px;"
        "font-weight:bold;text-shadow:0 1px #080f0f;box-shadow:inset 0 1px #53615c;}"
        "#pepis-session-tools .engraving {color:#ebc37d;}"
        "#pepis-session-tools #pepis-handle {border-radius:0 0 8px 8px;padding:0 9px;"
        "border-color:#b19362;background-image:linear-gradient(to bottom,#41382e,#262b28);}"
        "#pepis-session-tools button:checked {border-color:#91bea6;background-image:linear-gradient(to bottom,#34584c,#254238);}"
        "#pepis-session-tools button:checked .engraving {color:#b4edc8;}"
        "#pepis-session-tools #pepis-disconnect {background-image:linear-gradient(to bottom,#613f33,#412d27);}"
        "#pepis-session-tools button:hover,#pepis-session-tools #pepis-disconnect:hover {border-color:#ffe2a1;"
        "box-shadow:inset 0 0 0 1px #cda163;}"
        "#pepis-session-tools button:focus {outline:1px dashed #ffe2a1;outline-offset:-3px;}"
        "#pepis-session-tools button:disabled,#pepis-session-tools button:disabled .engraving {color:#b3b3a5;}"
        "#pepis-session-tools button:disabled {background-image:none;background-color:#282e2d;border-color:#5a6058;}", -1, NULL);
    gtk_style_context_add_provider_for_screen(gtk_widget_get_screen(window),
        GTK_STYLE_PROVIDER(css), GTK_STYLE_PROVIDER_PRIORITY_APPLICATION);
    g_object_unref(css);
    /* Own an input window above the protocol's native drawing area. A
     * windowless box can be visible while pointer clicks reach the peer. */
    GtkWidget *surface = gtk_event_box_new();
    gtk_event_box_set_visible_window(GTK_EVENT_BOX(surface), TRUE);
    gtk_widget_set_halign(surface, GTK_ALIGN_CENTER);
    gtk_widget_set_valign(surface, GTK_ALIGN_START);
    gtk_container_add(GTK_CONTAINER(surface), bar->overlay);
    gtk_overlay_add_overlay(GTK_OVERLAY(root), surface);
    gtk_overlay_set_overlay_pass_through(GTK_OVERLAY(root), surface, FALSE);
    gtk_widget_show_all(surface);
    gtk_widget_hide(bar->buttons);
    bar->tracking = g_timeout_add(100, check_pointer, bar);
    g_object_set_data_full(G_OBJECT(window), "pepis-session-bar", bar, free_bar);
    return G_SOURCE_REMOVE;
}

static gboolean on_map(GSignalInvocationHint *hint, guint n, const GValue *args, gpointer unused)
{
    GtkWidget *widget = g_value_get_object(args);
    if (GTK_IS_WINDOW(widget) &&
        g_strcmp0(gtk_widget_get_name(widget), "remmina-connection-window-fullscreen") == 0)
        g_idle_add_full(G_PRIORITY_DEFAULT_IDLE, attach_bar, g_object_ref(widget), g_object_unref);
    return TRUE;
}

G_MODULE_EXPORT void gtk_module_init(gint *argc, gchar ***argv)
{
    preview=g_getenv("PEPIS_REMOTE_PREVIEW");
    pictures=g_getenv("PEPIS_REMOTE_PICTURES");
    GType type=remmina_protocol_widget_get_type();
    g_type_class_ref(type);
    g_type_class_ref(GTK_TYPE_TOOL_BUTTON);
    g_signal_add_emission_hook(g_signal_lookup("connect",type),0,session_event,GINT_TO_POINTER(1),NULL);
    g_signal_add_emission_hook(g_signal_lookup("disconnect",type),0,session_event,NULL,NULL);
    g_signal_add_emission_hook(g_signal_lookup("map",GTK_TYPE_WIDGET),0,on_map,NULL,NULL);
    if (preview) g_timeout_add(700,refresh,NULL);
    g_unix_signal_add(SIGUSR1,close_session,NULL);
}
