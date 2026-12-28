mod status;
mod store;
mod takes;
mod theme;
mod wrap;

use std::cell::{Cell, RefCell};
use std::collections::HashSet;
use std::io::Write;
use std::process::{Command, Stdio};
use std::rc::Rc;
use std::time::{Duration, SystemTime};

use gtk4::glib::{self, ControlFlow};
use gtk4::prelude::*;
use gtk4::{
    gio, Align, Application, ApplicationWindow, Box, Button, CssProvider, Entry, Label, ListBox,
    ListBoxRow, Notebook, Orientation, PolicyType, ScrolledWindow, SearchEntry, SelectionMode,
    Separator, Switch, ToggleButton,
};

use store::Express;

fn main() {
    let app = Application::builder()
        .application_id("solutions.ormus.VoiceFlowPanel")
        .build();
    app.connect_activate(build);
    app.run();
}

fn build(app: &Application) {
    let window = ApplicationWindow::builder()
        .application(app)
        .title("Voice Flow")
        .default_width(960)
        .default_height(760)
        .build();

    let css = CssProvider::new();
    css.load_from_data(&theme::css(&theme::load()));
    gtk4::style_context_add_provider_for_display(
        &gtk4::gdk::Display::default().expect("display"),
        &css,
        gtk4::STYLE_PROVIDER_PRIORITY_APPLICATION,
    );

    let root = Box::new(Orientation::Vertical, 12);
    root.set_margin_top(18);
    root.set_margin_bottom(18);
    root.set_margin_start(18);
    root.set_margin_end(18);

    let head = Box::new(Orientation::Horizontal, 12);
    let title = Label::new(Some("Voice Flow"));
    title.add_css_class("title");
    title.set_halign(Align::Start);
    title.set_hexpand(true);
    let state = Label::new(Some(status::read_state()));
    state.add_css_class("state");
    state.set_halign(Align::End);
    head.append(&title);
    head.append(&state);
    let note = Label::new(Some(
        "Dictionary and substitutions apply on the next Super+H. Prompt writes the prompt you meant for your agent; Verbatim turns the clean-up off.",
    ));
    note.add_css_class("muted");
    note.set_halign(Align::Start);
    note.set_wrap(true);
    root.append(&head);
    root.append(&note);
    root.append(&numbers_row(&state));

    let express_row = wrap::row(8);
    let express_label = Label::new(Some("EXPRESS"));
    express_label.add_css_class("section");
    let prompt = ToggleButton::with_label("Prompt");
    let formal = ToggleButton::with_label("Formal");
    let casual = ToggleButton::with_label("Casual");
    let verbatim = ToggleButton::with_label("Verbatim");
    formal.set_group(Some(&prompt));
    casual.set_group(Some(&prompt));
    verbatim.set_group(Some(&prompt));
    match store::load_express(&store::conf_path()) {
        Express::Prompt => prompt.set_active(true),
        Express::Formal => formal.set_active(true),
        Express::Casual => casual.set_active(true),
        Express::Verbatim => verbatim.set_active(true),
    }
    for (button, value) in [
        (&prompt, Express::Prompt),
        (&formal, Express::Formal),
        (&casual, Express::Casual),
        (&verbatim, Express::Verbatim),
    ] {
        button.connect_toggled(move |button| {
            if button.is_active() {
                let _ = store::save_express(&store::conf_path(), value);
            }
        });
    }
    express_row.append(&express_label);
    express_row.append(&prompt);
    express_row.append(&formal);
    express_row.append(&casual);
    express_row.append(&verbatim);
    root.append(&express_row);
    root.append(&controls_row());
    root.append(&actions_row());

    // The takes first: every dictation, newest first, one click to copy. The dictionary and
    // the substitutions are the second tab.
    let book = Notebook::new();
    book.set_vexpand(true);
    book.append_page(&takes_page(), Some(&Label::new(Some("Takes"))));
    let columns = Box::new(Orientation::Horizontal, 16);
    columns.set_vexpand(true);
    columns.set_margin_top(10);
    columns.append(&dictionary_column());
    columns.append(&Separator::new(Orientation::Vertical));
    columns.append(&substitution_column());
    book.append_page(&columns, Some(&Label::new(Some("Dictionary"))));
    root.append(&book);

    window.set_child(Some(&root));
    window.present();
}

/// At most this many takes are drawn; the search reaches all of them, the web page pages them.
const TAKES_SHOWN: usize = 200;

/// Search, a filter, a count, Copy last take, then the takes newest first. Redrawn when the log
/// changes (checked every 1.5 s), the search changes, or the filter changes.
fn takes_page() -> Box {
    let page = Box::new(Orientation::Vertical, 8);
    page.set_margin_top(10);

    let bar = wrap::row(8);
    let search = SearchEntry::new();
    search.set_placeholder_text(Some("Search what you said"));
    search.set_hexpand(true);
    bar.append(&search);
    let kind = Rc::new(Cell::new("all"));
    let kinds = Box::new(Orientation::Horizontal, 8);
    bar.append(&kinds);
    let mut group: Option<ToggleButton> = None;
    let mut kind_buttons = Vec::new();
    for (caption, value) in [
        ("All", "all"),
        ("On the clipboard", "clipboard"),
        ("Dropped", "dropped"),
    ] {
        let button = ToggleButton::with_label(caption);
        button.add_css_class("quiet");
        if let Some(first) = &group {
            button.set_group(Some(first));
        } else {
            button.set_active(true);
            group = Some(button.clone());
        }
        kinds.append(&button);
        kind_buttons.push((button, value));
    }
    let count = Label::new(None);
    count.add_css_class("muted");
    bar.append(&count);
    let copy_last = Button::with_label("Copy last take");
    bar.append(&copy_last);
    page.append(&bar);

    let list = ListBox::new();
    list.set_selection_mode(SelectionMode::None);
    list.add_css_class("takes");
    let scroll = ScrolledWindow::builder()
        .child(&list)
        .vexpand(true)
        .hscrollbar_policy(PolicyType::Never)
        .build();
    page.append(&scroll);

    let history = store::data_dir().join("history.jsonl");
    let last: Rc<RefCell<String>> = Rc::new(RefCell::new(String::new()));
    let view = View::default();
    let draw = {
        let view = view.clone();
        let (list, search, count, kind, last, history) = (
            list.clone(),
            search.clone(),
            count.clone(),
            kind.clone(),
            last.clone(),
            history.clone(),
        );
        Rc::new(move || {
            let all = takes::parse(&std::fs::read_to_string(&history).unwrap_or_default());
            let last_paste = store::load_last_paste(&store::last_paste_path());
            // The last words that landed: a dropped take's heard words are not a dictation.
            *last.borrow_mut() = takes::last_landed(&all)
                .map(str::to_string)
                .unwrap_or_else(|| last_paste.clone());
            let query = search.text().to_string();
            let want = kind.get();
            let hits: Vec<&takes::Take> = all
                .iter()
                .filter(|t| match want {
                    "clipboard" => t.outcome == "clipboard",
                    "dropped" => t.outcome == "dropped",
                    _ => true,
                })
                .filter(|t| t.matches(&query))
                .collect();
            count.set_text(&if query.trim().is_empty() && want == "all" {
                format!("{} takes", all.len())
            } else {
                format!("{} of {} takes", hits.len(), all.len())
            });
            while let Some(child) = list.first_child() {
                list.remove(&child);
            }
            let (today, yesterday) = (status::local_date(), status::yesterday());
            // With the text off, the takes carry counts only: the last text that landed comes first.
            if !all.iter().any(|t| !t.text.is_empty()) && !last_paste.is_empty() && want == "all" {
                list.append(&paste_row(&last_paste, &view));
            }
            for t in hits.iter().take(TAKES_SHOWN) {
                list.append(&take_row(t, &today, &yesterday, &view));
            }
            if hits.is_empty() {
                let none = Label::new(Some(if all.is_empty() {
                    "No takes yet. Press Super+H to dictate."
                } else {
                    "No take matches."
                }));
                none.add_css_class("muted");
                none.set_margin_top(16);
                list.append(&none);
            } else if hits.len() > TAKES_SHOWN {
                let more = Label::new(Some(&format!(
                    "{} older takes: search for them, or open the web page.",
                    hits.len() - TAKES_SHOWN
                )));
                more.add_css_class("muted");
                more.set_margin_top(8);
                list.append(&more);
            }
        })
    };
    draw();

    {
        let draw = draw.clone();
        search.connect_search_changed(move |_| draw());
    }
    for (button, value) in kind_buttons {
        let (draw, kind) = (draw.clone(), kind.clone());
        button.connect_toggled(move |b| {
            if b.is_active() {
                kind.set(value);
                draw();
            }
        });
    }
    copy_last.connect_clicked(move |b| copy(b, &last.borrow()));

    // Redraw only when the log changed: a redraw clears a selection in progress.
    let stamp = |p: &std::path::Path| {
        std::fs::metadata(p)
            .ok()
            .map(|m| (m.len(), m.modified().unwrap_or(SystemTime::UNIX_EPOCH)))
    };
    let seen = Cell::new(stamp(&history));
    glib::timeout_add_local(Duration::from_millis(1500), move || {
        // Never under a selection in the active window: the person may be about to copy it. The
        // next tick tries again.
        let selecting = view.picked.borrow().as_ref().is_some_and(|(label, _)| {
            let active = label
                .root()
                .and_downcast::<gtk4::Window>()
                .is_some_and(|w| w.is_active());
            active && label.is_mapped() && selected(label).is_some()
        });
        if selecting {
            return ControlFlow::Continue;
        }
        let now = stamp(&history);
        if now != seen.get() {
            seen.set(now);
            draw();
        }
        ControlFlow::Continue
    });
    page
}

fn take_label(text: &str) -> Label {
    let label = Label::new(Some(text));
    label.set_wrap(true);
    label.set_wrap_mode(gtk4::pango::WrapMode::WordChar);
    label.set_xalign(0.0);
    label.set_halign(Align::Fill);
    label.set_selectable(true);
    label
}

fn day_label(day: &str, today: &str, yesterday: &str) -> String {
    if day == today {
        "Today".into()
    } else if day == yesterday {
        "Yesterday".into()
    } else {
        day.into()
    }
}

/// What a redraw keeps: the parts of a take that are open, and the words that are selected.
#[derive(Clone, Default)]
struct View {
    open: Rc<RefCell<HashSet<String>>>,
    picked: Rc<RefCell<Option<(Label, Button)>>>,
}

/// One take: when and how, its buttons, then the words (or why it was dropped and what was
/// heard). Copy takes all of it, or the selected words; Sentences shows one button per sentence.
fn take_row(t: &takes::Take, today: &str, yesterday: &str, view: &View) -> ListBoxRow {
    let dropped = t.outcome == "dropped";
    let how = match t.outcome.as_str() {
        "clipboard" => "on the clipboard",
        other => other,
    };
    let words = if dropped {
        String::new()
    } else {
        format!(" · {} words", t.words)
    };
    let when = day_label(t.day(), today, yesterday);
    let (row, col, head) = row_frame(&format!("{when} {} · {how}{words}", t.time()));
    if dropped {
        let nothing = if t.raw.is_empty() {
            " Nothing was kept."
        } else {
            ""
        };
        let why = takes::plain_reason(&t.dropped);
        let reason = Label::new(Some(&format!("Not pasted: {why}.{nothing}")));
        reason.add_css_class("warn");
        reason.set_halign(Align::Start);
        reason.set_wrap(true);
        col.append(&reason);
        if !t.raw.is_empty() {
            words_block(&col, &head, &t.raw, &t.ts, view);
        }
    } else if !t.text.is_empty() {
        words_block(&col, &head, &t.text, &t.ts, view);
        if !t.raw.is_empty() {
            let heard = Box::new(Orientation::Vertical, 4);
            let bar = Box::new(Orientation::Horizontal, 8);
            let caption = Label::new(Some("Heard, before the clean-up"));
            caption.add_css_class("muted");
            caption.set_halign(Align::Start);
            caption.set_hexpand(true);
            bar.append(&caption);
            heard.append(&bar);
            let raw = take_label(&t.raw);
            raw.add_css_class("heard");
            bar.append(&copy_button(&raw, &t.raw, view));
            heard.append(&raw);
            let toggle = open_button("Heard", format!("{} heard", t.ts), &heard, view);
            head.prepend(&toggle);
            col.append(&heard);
        }
    } else {
        let none = Label::new(Some("Words not kept (counts only when this take ran)."));
        none.add_css_class("muted");
        none.set_halign(Align::Start);
        none.set_wrap(true);
        col.append(&none);
    }
    row
}

/// A row with its caption on the left and room for buttons on the right: (row, column, buttons).
fn row_frame(caption: &str) -> (ListBoxRow, Box, Box) {
    let col = Box::new(Orientation::Vertical, 6);
    col.set_margin_top(8);
    col.set_margin_bottom(8);
    col.set_margin_start(10);
    col.set_margin_end(10);
    let line = wrap::row(8);
    let meta = Label::new(Some(caption));
    meta.add_css_class("muted");
    meta.set_xalign(0.0);
    meta.set_hexpand(true);
    let buttons = Box::new(Orientation::Horizontal, 6);
    buttons.add_css_class("small");
    line.append(&meta);
    line.append(&buttons);
    col.append(&line);
    let row = ListBoxRow::new();
    row.set_activatable(false);
    row.set_child(Some(&col));
    (row, col, buttons)
}

/// The words, their Copy button, and Sentences when there is more than one.
fn words_block(col: &Box, head: &Box, text: &str, key: &str, view: &View) {
    let label = take_label(text);
    let parts = takes::sentences(text);
    if parts.len() > 1 {
        let list = Box::new(Orientation::Vertical, 4);
        for part in parts {
            list.append(&sentence_button(part));
        }
        let toggle = open_button("Sentences", format!("{key} sentences"), &list, view);
        label.set_visible(!toggle.is_active());
        toggle.connect_toggled({
            let label = label.clone();
            move |b| label.set_visible(!b.is_active())
        });
        head.append(&toggle);
        col.append(&list);
    }
    head.append(&copy_button(&label, text, view));
    col.append(&label);
}

/// A button that shows and hides a part of a take; `View::open` remembers it over a redraw.
fn open_button(caption: &str, key: String, part: &Box, view: &View) -> ToggleButton {
    let button = ToggleButton::with_label(caption);
    button.add_css_class("quiet");
    button.set_active(view.open.borrow().contains(&key));
    part.set_visible(button.is_active());
    let (part, open) = (part.clone(), view.open.clone());
    button.connect_toggled(move |b| {
        part.set_visible(b.is_active());
        if b.is_active() {
            open.borrow_mut().insert(key.clone());
        } else {
            open.borrow_mut().remove(&key);
        }
    });
    button
}

/// One sentence: a click copies it, and the row lights up for a moment.
fn sentence_button(text: &str) -> Button {
    let label = Label::new(Some(text));
    label.set_wrap(true);
    label.set_wrap_mode(gtk4::pango::WrapMode::WordChar);
    label.set_xalign(0.0);
    let button = Button::new();
    button.add_css_class("sentence");
    button.set_tooltip_text(Some("Copy this sentence"));
    button.set_child(Some(&label));
    let text = text.to_string();
    button.connect_clicked(move |b| {
        to_clipboard(b, &text);
        b.add_css_class("copied");
        let b = b.clone();
        glib::timeout_add_local_once(Duration::from_millis(900), move || {
            b.remove_css_class("copied")
        });
    });
    button
}

fn paste_row(text: &str, view: &View) -> ListBoxRow {
    let (row, col, head) = row_frame("The last text that landed");
    words_block(&col, &head, text, "last", view);
    row
}

const COPY: &str = "Copy";
const COPY_SELECTION: &str = "Copy selection";

/// Copies the words selected in `label`, or all of `text`. The caption says which.
fn copy_button(label: &Label, text: &str, view: &View) -> Button {
    let button = Button::with_label(COPY);
    let all = text.to_string();
    button.connect_clicked({
        let label = label.clone();
        move |b| {
            let part = selected(&label);
            to_clipboard(b, part.as_ref().unwrap_or(&all));
            b.set_label("Copied");
            let (label, b) = (label.clone(), b.clone());
            glib::timeout_add_local_once(Duration::from_millis(1500), move || {
                // A copied selection ends here, unless the person selected other words by now.
                if part.is_some() && selected(&label) == part {
                    label.select_region(0, 0);
                }
                let has = selected(&label).is_some();
                b.set_label(if has { COPY_SELECTION } else { COPY });
            });
        }
    });
    // GtkLabel has no signal for its selection: look after each mouse button or key release.
    let watch = gtk4::EventControllerLegacy::new();
    watch.set_propagation_phase(gtk4::PropagationPhase::Capture);
    // Weak: the button holds the label and the label holds this controller, so a strong
    // reference here would keep every drawn row alive.
    let (label_, button_, picked) = (label.downgrade(), button.downgrade(), view.picked.clone());
    watch.connect_event(move |_, event| {
        use gtk4::gdk::EventType::{ButtonRelease, KeyRelease};
        if matches!(event.event_type(), ButtonRelease | KeyRelease) {
            if let (Some(label), Some(button)) = (label_.upgrade(), button_.upgrade()) {
                let picked = picked.clone();
                glib::idle_add_local_once(move || mark_selection(&label, &button, &picked));
            }
        }
        glib::Propagation::Proceed
    });
    label.add_controller(watch);
    button
}

/// One selection at a time in the list: a new one clears the one before.
fn mark_selection(label: &Label, button: &Button, picked: &RefCell<Option<(Label, Button)>>) {
    let has = selected(label).is_some();
    let before = picked.replace(has.then(|| (label.clone(), button.clone())));
    if let Some((old_label, old_button)) = before.filter(|(l, _)| l != label) {
        old_label.select_region(0, 0);
        old_button.set_label(COPY);
    }
    button.set_label(if has { COPY_SELECTION } else { COPY });
}

fn selected(label: &Label) -> Option<String> {
    let (start, end) = label.selection_bounds()?;
    let words: String = label
        .text()
        .chars()
        .skip(start as usize)
        .take((end - start) as usize)
        .collect();
    (!words.trim().is_empty()).then_some(words)
}

/// wl-copy holds the selection after the panel closes (a GTK clipboard ends with its window on
/// Wayland); GTK's own clipboard when wl-copy is not there.
fn to_clipboard(button: &Button, text: &str) {
    let held = Command::new("wl-copy")
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .and_then(|mut child| {
            if let Some(mut stdin) = child.stdin.take() {
                stdin.write_all(text.as_bytes())?;
            }
            child.wait()
        })
        .map(|status| status.success())
        .unwrap_or(false);
    if !held {
        button.clipboard().set_text(text);
    }
}

/// Copies, and the button says so for a moment.
fn copy(button: &Button, text: &str) {
    if text.is_empty() {
        return;
    }
    to_clipboard(button, text);
    let was = button.label().map(|l| l.to_string()).unwrap_or_default();
    if was == "Copied" {
        return;
    }
    button.set_label("Copied");
    let b = button.clone();
    glib::timeout_add_local_once(Duration::from_millis(1500), move || b.set_label(&was));
}

fn section(text: &str) -> Label {
    let label = Label::new(Some(text));
    label.add_css_class("section");
    label.set_halign(Align::Start);
    label
}

fn dictionary_column() -> Box {
    let column = Box::new(Orientation::Vertical, 8);
    column.set_hexpand(true);
    column.append(&section("Dictionary"));
    let hint = Label::new(Some("Words Whisper should prefer."));
    hint.add_css_class("muted");
    hint.set_halign(Align::Start);
    column.append(&hint);

    let terms = Rc::new(RefCell::new(store::load_vocab(&store::vocab_path())));
    let list = ListBox::new();
    list.set_selection_mode(SelectionMode::Single);
    let scroll = scrolled(&list);
    fill_labels(&list, &terms.borrow());
    column.append(&scroll);

    let add_row = Box::new(Orientation::Horizontal, 8);
    let entry = Entry::new();
    entry.set_placeholder_text(Some("Add a word"));
    entry.set_hexpand(true);
    let add = Button::with_label("Add");
    let remove = Button::with_label("Remove");
    add_row.append(&entry);
    add_row.append(&add);
    add_row.append(&remove);
    column.append(&add_row);

    let terms_add = Rc::clone(&terms);
    let list_add = list.clone();
    let entry_add = entry.clone();
    let commit: Rc<dyn Fn()> = Rc::new(move || {
        let term = entry_add.text().trim().to_string();
        if term.is_empty() {
            return;
        }
        let mut owned = terms_add.borrow_mut();
        if !owned.iter().any(|have| have == &term) {
            owned.push(term);
            let _ = store::save_vocab(&store::vocab_path(), &owned);
            fill_labels(&list_add, &owned);
        }
        entry_add.set_text("");
    });
    add.connect_clicked({
        let commit = Rc::clone(&commit);
        move |_| commit()
    });
    entry.connect_activate(move |_| commit());

    remove.connect_clicked(move |_| {
        let Some(row) = list.selected_row() else {
            return;
        };
        let Some(label) = row_label(&row) else {
            return;
        };
        let mut owned = terms.borrow_mut();
        owned.retain(|term| term != &label);
        let _ = store::save_vocab(&store::vocab_path(), &owned);
        fill_labels(&list, &owned);
    });

    column
}

fn substitution_column() -> Box {
    let column = Box::new(Orientation::Vertical, 8);
    column.set_hexpand(true);
    column.append(&section("Substitutions"));
    let hint = Label::new(Some("What was heard, and what you meant."));
    hint.add_css_class("muted");
    hint.set_halign(Align::Start);
    column.append(&hint);

    let rows = Rc::new(RefCell::new(store::load_substitutions(
        &store::substitutions_path(),
    )));
    let list = ListBox::new();
    list.set_selection_mode(SelectionMode::Single);
    fill_subs(&list, &rows.borrow());
    column.append(&scrolled(&list));

    let heard = Entry::new();
    heard.set_placeholder_text(Some("Heard"));
    heard.set_hexpand(true);
    let meant = Entry::new();
    meant.set_placeholder_text(Some("Meant"));
    meant.set_hexpand(true);
    let add = Button::with_label("Add");
    let remove = Button::with_label("Remove");
    let fields = Box::new(Orientation::Horizontal, 8);
    fields.append(&heard);
    fields.append(&meant);
    fields.append(&add);
    fields.append(&remove);
    column.append(&fields);

    let rows_add = Rc::clone(&rows);
    let list_add = list.clone();
    let heard_add = heard.clone();
    let meant_add = meant.clone();
    let commit: Rc<dyn Fn()> = Rc::new(move || {
        let heard_text = heard_add.text().trim().to_string();
        let meant_text = meant_add.text().trim().to_string();
        if heard_text.is_empty() || meant_text.is_empty() {
            return;
        }
        let mut owned = rows_add.borrow_mut();
        owned.retain(|row| !row.heard.eq_ignore_ascii_case(&heard_text));
        owned.push(store::Substitution {
            heard: heard_text,
            canonical: meant_text,
        });
        let _ = store::save_substitutions(&store::substitutions_path(), &owned);
        fill_subs(&list_add, &owned);
        heard_add.set_text("");
        meant_add.set_text("");
    });
    add.connect_clicked({
        let commit = Rc::clone(&commit);
        move |_| commit()
    });
    meant.connect_activate(move |_| commit());

    remove.connect_clicked(move |_| {
        let Some(row) = list.selected_row() else {
            return;
        };
        let Some(index) = row.index().try_into().ok() else {
            return;
        };
        let mut owned = rows.borrow_mut();
        if index < owned.len() {
            owned.remove(index);
            let _ = store::save_substitutions(&store::substitutions_path(), &owned);
            fill_subs(&list, &owned);
        }
    });

    column
}

fn scrolled(list: &ListBox) -> ScrolledWindow {
    ScrolledWindow::builder()
        .child(list)
        .vexpand(true)
        .hscrollbar_policy(PolicyType::Never)
        .min_content_height(220)
        .build()
}

fn fill_labels(list: &ListBox, terms: &[String]) {
    while let Some(child) = list.first_child() {
        list.remove(&child);
    }
    for term in terms {
        let label = Label::new(Some(term));
        label.set_halign(Align::Start);
        label.set_margin_top(4);
        label.set_margin_bottom(4);
        label.set_margin_start(8);
        label.set_margin_end(8);
        let row = ListBoxRow::new();
        row.set_child(Some(&label));
        list.append(&row);
    }
}

fn fill_subs(list: &ListBox, rows: &[store::Substitution]) {
    while let Some(child) = list.first_child() {
        list.remove(&child);
    }
    for row in rows {
        let label = Label::new(Some(&format!("{}   →   {}", row.heard, row.canonical)));
        label.set_halign(Align::Start);
        label.set_margin_top(4);
        label.set_margin_bottom(4);
        label.set_margin_start(8);
        label.set_margin_end(8);
        let item = ListBoxRow::new();
        item.set_child(Some(&label));
        list.append(&item);
    }
}

fn row_label(row: &ListBoxRow) -> Option<String> {
    row.child()
        .and_then(|child| child.downcast::<Label>().ok())
        .map(|label| label.text().to_string())
}

/// Today's numbers and the engine, refreshed on timers: the state word
/// every 400 ms, the counts every 2 s, the host probe every 10 s off the
/// main thread (a dead host costs 300 ms).
fn numbers_row(state: &Label) -> Box {
    let row = wrap::row(20);
    let (dictations, dictations_v) = number("dictations today");
    let (words, words_v) = number("words today");
    let (speed, speed_v) = number("avg transcribe");
    let (dropped, dropped_v) = number("dropped today");
    row.append(&dictations);
    row.append(&words);
    row.append(&speed);
    row.append(&dropped);
    let engine = Label::new(Some("engine · —"));
    engine.add_css_class("muted");
    engine.set_halign(Align::End);
    engine.set_hexpand(true);
    engine.set_valign(Align::End);
    row.append(&engine);

    let history = store::data_dir().join("history.jsonl");
    let backend = store::data_dir().join("backend.state");
    let refresh = {
        let (dictations_v, words_v, speed_v, dropped_v) = (
            dictations_v.clone(),
            words_v.clone(),
            speed_v.clone(),
            dropped_v.clone(),
        );
        move || {
            let t = status::read_today(&history);
            dictations_v.set_text(&t.dictations.to_string());
            dropped_v.set_text(&t.dropped.to_string());
            words_v.set_text(&t.words.to_string());
            speed_v.set_text(
                &t.avg_ms
                    .map(|ms| format!("{:.1} s", ms as f64 / 1000.0))
                    .unwrap_or_else(|| "—".into()),
            );
        }
    };
    refresh();
    glib::timeout_add_local(Duration::from_millis(2000), move || {
        refresh();
        ControlFlow::Continue
    });

    let state = state.clone();
    glib::timeout_add_local(Duration::from_millis(400), move || {
        let word = status::read_state();
        if state.text() != word {
            state.set_text(word);
        }
        ControlFlow::Continue
    });

    let probe = {
        let engine = engine.clone();
        move || {
            let last = std::fs::read_to_string(&backend).unwrap_or_default();
            let engine = engine.clone();
            glib::spawn_future_local(async move {
                let hosts = status::read_hosts();
                let probe_hosts = hosts.clone();
                let up = gio::spawn_blocking(move || status::reachable(&probe_hosts))
                    .await
                    .ok()
                    .flatten();
                engine.set_text(&format!(
                    "engine · last {} · {}",
                    status::backend_label(last.trim(), &hosts),
                    up.map(|n| format!("{n} answers"))
                        .unwrap_or_else(|| "no host answers".into())
                ));
            });
        }
    };
    probe();
    glib::timeout_add_local(Duration::from_millis(10_000), move || {
        probe();
        ControlFlow::Continue
    });
    row
}

fn number(caption: &str) -> (Box, Label) {
    let column = Box::new(Orientation::Vertical, 2);
    let value = Label::new(Some("—"));
    value.add_css_class("number");
    value.set_halign(Align::Start);
    let label = Label::new(Some(caption));
    label.add_css_class("muted");
    label.set_halign(Align::Start);
    column.append(&value);
    column.append(&label);
    (column, value)
}

/// The dictation settings voice-flow reads from the conf on every press.
/// Each control writes its one key in place; nothing restarts.
fn controls_row() -> Box {
    let conf = store::load_conf(&store::conf_path());
    let row = wrap::row(12);
    let methods = Box::new(Orientation::Horizontal, 8);
    let method_label = Label::new(Some("INJECT"));
    method_label.add_css_class("section");
    methods.append(&method_label);
    row.append(&methods);

    let current = conf
        .get("VOICE_FLOW_METHOD")
        .map(String::as_str)
        .unwrap_or("auto");
    let mut group: Option<ToggleButton> = None;
    for value in ["auto", "type", "paste"] {
        let button = ToggleButton::with_label(value);
        button.add_css_class("quiet"); // the tone keeps the one gold on this view
        if let Some(first) = &group {
            button.set_group(Some(first));
        }
        button.set_active(value == current);
        button.connect_toggled(move |b| {
            if b.is_active() {
                let _ = store::save_key(&store::conf_path(), "VOICE_FLOW_METHOD", value);
            }
        });
        methods.append(&button);
        if group.is_none() {
            group = Some(button);
        }
    }

    for (caption, key, on, off) in [
        ("AI cleanup", "VOICE_FLOW_REWRITE", "on", "off"),
        ("Pill", "VOICE_FLOW_PILL", "1", "0"),
        ("Live words", "VOICE_FLOW_PARTIALS", "1", "0"),
        ("Keep text in history", "VOICE_FLOW_LOG_TEXT", "1", "0"),
    ] {
        let default = if key == "VOICE_FLOW_LOG_TEXT" {
            off
        } else {
            on
        };
        let active = conf.get(key).map(String::as_str).unwrap_or(default) == on;
        let switch = Switch::new();
        switch.set_active(active);
        switch.set_valign(Align::Center);
        switch.connect_state_set(move |_, state| {
            let _ = store::save_key(&store::conf_path(), key, if state { on } else { off });
            glib::Propagation::Proceed
        });
        let caption = Label::new(Some(caption));
        caption.add_css_class("muted");
        let pair = Box::new(Orientation::Horizontal, 6);
        pair.append(&switch);
        pair.append(&caption);
        row.append(&pair);
    }
    row
}

/// Dictate and Agent run voice-flow as the key bind does; Web page opens
/// the take list and the numbers in the browser; App profiles opens the terminal list in the editor.
fn actions_row() -> Box {
    let row = wrap::row(8);
    for (caption, command) in [
        ("Dictate · Super+H", vec!["voice-flow"]),
        ("Agent", vec!["voice-flow", "agent"]),
        ("Web page", vec!["voice-flow-web"]),
    ] {
        let button = Button::with_label(caption);
        button.connect_clicked(move |_| {
            let _ = std::process::Command::new(command[0])
                .args(&command[1..])
                .spawn();
        });
        row.append(&button);
    }
    let profiles = Button::with_label("App profiles");
    profiles.connect_clicked(|_| {
        let path = store::config_dir().join("app-profiles.conf");
        let _ = std::process::Command::new("xdg-open").arg(path).spawn();
    });
    row.append(&profiles);
    row
}
