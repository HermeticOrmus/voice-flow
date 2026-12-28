//! A row that breaks into lines when the window is narrow, the way words wrap. GtkFlowBox lines
//! its children up in columns, so one wide child widens a whole column; here each keeps its width.

use gtk4::glib;
use gtk4::prelude::*;
use gtk4::subclass::prelude::*;
use gtk4::{Orientation, SizeRequestMode, Widget};

/// Lines of children by index: a child goes to the next line when it does not fit.
fn lines(widths: &[i32], gap: i32, width: i32) -> Vec<Vec<usize>> {
    let mut out: Vec<Vec<usize>> = Vec::new();
    let mut used = 0;
    for (i, w) in widths.iter().enumerate() {
        match out.last_mut() {
            Some(line) if used + gap + w <= width => {
                line.push(i);
                used += gap + w;
            }
            _ => {
                out.push(vec![i]);
                used = *w;
            }
        }
    }
    out
}

/// A child and the rectangle it gets.
struct Placed {
    child: Widget,
    x: i32,
    y: i32,
    width: i32,
    height: i32,
}

mod imp {
    use super::*;

    #[derive(Default)]
    pub struct WrapLayout {
        pub gap: std::cell::Cell<i32>,
    }

    #[glib::object_subclass]
    impl ObjectSubclass for WrapLayout {
        const NAME: &'static str = "VoiceFlowWrapLayout";
        type Type = super::WrapLayout;
        type ParentType = gtk4::LayoutManager;
    }

    impl ObjectImpl for WrapLayout {}

    impl WrapLayout {
        /// Each visible child with the width it gets: its natural width, at most the row's.
        fn children(widget: &Widget, width: i32) -> Vec<(Widget, i32)> {
            let mut out = Vec::new();
            let mut next = widget.first_child();
            while let Some(child) = next {
                next = child.next_sibling();
                if child.should_layout() {
                    let (min, natural, _, _) = child.measure(Orientation::Horizontal, -1);
                    out.push((child, natural.min(width).max(min)));
                }
            }
            out
        }

        /// Every child's place in a row of this width, and the height of it all.
        /// A child that expands takes the room left on its line.
        fn place(&self, widget: &Widget, width: i32) -> (Vec<Placed>, i32) {
            let gap = self.gap.get();
            let mut children = Self::children(widget, width);
            let widths: Vec<i32> = children.iter().map(|c| c.1).collect();
            let (mut out, mut y) = (Vec::new(), 0);
            for line in lines(&widths, gap, width) {
                let used: i32 =
                    line.iter().map(|i| widths[*i]).sum::<i32>() + gap * (line.len() as i32 - 1);
                if let Some(i) = line.iter().find(|i| children[**i].0.hexpands()) {
                    children[*i].1 += (width - used).max(0);
                }
                let height = line
                    .iter()
                    .map(|i| {
                        let (child, w) = &children[*i];
                        child.measure(Orientation::Vertical, *w).1
                    })
                    .max()
                    .unwrap_or(0);
                if y > 0 {
                    y += gap;
                }
                let mut x = 0;
                for i in line {
                    let (child, width) = children[i].clone();
                    out.push(Placed {
                        child,
                        x,
                        y,
                        width,
                        height,
                    });
                    x += width + gap;
                }
                y += height;
            }
            (out, y)
        }
    }

    impl LayoutManagerImpl for WrapLayout {
        fn request_mode(&self, _: &Widget) -> SizeRequestMode {
            SizeRequestMode::HeightForWidth
        }

        fn measure(&self, widget: &Widget, o: Orientation, size: i32) -> (i32, i32, i32, i32) {
            let children = Self::children(widget, i32::MAX);
            if o == Orientation::Horizontal {
                let min = children
                    .iter()
                    .map(|(c, _)| c.measure(Orientation::Horizontal, -1).0)
                    .max()
                    .unwrap_or(0);
                let gaps = self.gap.get() * (children.len() as i32 - 1).max(0);
                let natural = children.iter().map(|c| c.1).sum::<i32>() + gaps;
                return (min, natural.max(min), -1, -1);
            }
            let width = if size < 0 { i32::MAX } else { size };
            let height = self.place(widget, width).1;
            (height, height, -1, -1)
        }

        fn allocate(&self, widget: &Widget, width: i32, _: i32, _: i32) {
            for p in self.place(widget, width).0 {
                p.child
                    .size_allocate(&gtk4::Allocation::new(p.x, p.y, p.width, p.height), -1);
            }
        }
    }
}

glib::wrapper! {
    pub struct WrapLayout(ObjectSubclass<imp::WrapLayout>) @extends gtk4::LayoutManager;
}

/// A box whose children wrap, `gap` pixels apart both ways.
pub fn row(gap: i32) -> gtk4::Box {
    let layout: WrapLayout = glib::Object::new();
    layout.imp().gap.set(gap);
    let row = gtk4::Box::new(Orientation::Horizontal, 0);
    row.set_layout_manager(Some(layout));
    row
}

#[cfg(test)]
mod tests {
    use super::lines;

    #[test]
    fn a_wide_row_stays_one_line() {
        assert_eq!(lines(&[100, 100, 100], 10, 320), vec![vec![0, 1, 2]]);
    }

    #[test]
    fn a_child_that_does_not_fit_starts_the_next_line() {
        assert_eq!(lines(&[100, 100, 100], 10, 319), vec![vec![0, 1], vec![2]]);
    }

    #[test]
    fn a_child_wider_than_the_row_has_a_line_of_its_own() {
        assert_eq!(
            lines(&[50, 900, 50], 10, 300),
            vec![vec![0], vec![1], vec![2]]
        );
    }

    #[test]
    fn every_child_is_placed_once() {
        for width in [1, 60, 130, 999] {
            let placed: Vec<usize> = lines(&[40, 70, 20, 90], 8, width).concat();
            assert_eq!(placed, vec![0, 1, 2, 3], "width {width}");
        }
    }
}
