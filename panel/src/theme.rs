//! The desktop theme. Omarchy keeps the current theme at
//! `$XDG_STATE_HOME/omarchy/current/theme/colors.toml`; the panel draws with
//! seven roles taken from it, and falls back to the built-in Ormus palette.
use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;

pub struct Theme {
    pub ground: String,
    pub raised: String,
    pub ink: String,
    pub muted: String,
    pub accent: String,
    pub warn: String,
    pub ok: String,
}

pub fn colors_path() -> PathBuf {
    let base = std::env::var_os("XDG_STATE_HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            let home = std::env::var_os("HOME")
                .map(PathBuf::from)
                .unwrap_or_default();
            home.join(".local").join("state")
        });
    base.join("omarchy")
        .join("current")
        .join("theme")
        .join("colors.toml")
}

/// `key = "#RRGGBB"` lines; anything else is skipped.
pub fn parse(text: &str) -> HashMap<String, String> {
    let mut map = HashMap::new();
    for line in text.lines() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let Some((key, value)) = line.split_once('=') else {
            continue;
        };
        let value = value.trim().trim_matches('"');
        let is_hex = value.len() == 7
            && value.starts_with('#')
            && value[1..].chars().all(|c| c.is_ascii_hexdigit());
        if is_hex {
            map.insert(key.trim().to_string(), value.to_uppercase());
        }
    }
    map
}

pub fn from_map(map: &HashMap<String, String>) -> Theme {
    let pick = |keys: &[&str], fallback: &str| {
        keys.iter()
            .find_map(|k| map.get(*k).cloned())
            .unwrap_or_else(|| fallback.to_string())
    };
    Theme {
        ground: pick(&["background"], "#0B0B0D"),
        raised: pick(&["lighter_background"], "#141318"),
        ink: pick(&["foreground"], "#E8E4DA"),
        muted: pick(&["dark_foreground", "muted"], "#8A857A"),
        accent: pick(&["accent"], "#D29E3D"),
        warn: pick(&["red"], "#CC6633"),
        ok: pick(&["bright_green", "green"], "#7ABB9A"),
    }
}

pub fn load() -> Theme {
    from_map(&parse(
        &fs::read_to_string(colors_path()).unwrap_or_default(),
    ))
}

/// The accent marks one thing only: the tone that is set. Borders and hovers are the ink
/// at a low alpha, so they follow any desktop theme.
pub fn css(t: &Theme) -> String {
    format!(
        "window {{ background: {ground}; }}
         * {{ box-shadow: none; text-shadow: none; -gtk-icon-shadow: none; }}
         label {{ color: {ink}; }}
         .title {{ color: {ink}; font-weight: 600; font-size: 17px; }}
         .muted {{ color: {muted}; font-size: 12px; }}
         .section {{ color: {muted}; font-weight: 600; font-size: 12px; }}
         entry, textview, textview text {{ background: {ground}; color: {ink}; }}
         entry {{ border: 1px solid alpha({ink}, 0.14); border-radius: 6px; min-height: 32px; padding: 0 10px; outline: none; }}
         entry:focus-within {{ border-color: alpha({ink}, 0.45); }}
         list, row {{ background: {raised}; color: {ink}; }}
         list {{ border: 1px solid alpha({ink}, 0.10); border-radius: 8px; }}
         row {{ padding: 2px 4px; }}
         row:hover {{ background: alpha({ink}, 0.03); }}
         row:selected {{ background: alpha({ink}, 0.06); }}
         button {{ background: {raised}; color: {ink}; background-image: none; border: 1px solid alpha({ink}, 0.14); border-radius: 6px; min-height: 30px; padding: 0 12px; font-weight: 500; }}
         button:hover {{ background: alpha({ink}, 0.07); }}
         windowcontrols > button {{ min-height: 0; padding: 0; border: none; background: none; }}
         button:checked {{ background: {accent}; color: {ground}; }}
         button:checked label {{ color: {ground}; }}
         button.quiet {{ border-color: transparent; background: transparent; }}
         button.quiet:hover {{ background: alpha({ink}, 0.07); }}
         button.quiet:checked {{ background: {ink}; color: {ground}; }}
         switch {{ border: 1px solid transparent; outline: none; background: alpha({ink}, 0.16); }}
         switch:focus-visible {{ border-color: alpha({ink}, 0.6); }}
         switch slider {{ background: {ink}; border: none; }}
         switch:checked {{ background: {muted}; }}
         .warn {{ color: {warn}; }}
         .ok {{ color: {ok}; }}
         .state {{ color: {muted}; font-size: 13px; }}
         .heard {{ color: {muted}; font-style: italic; }}
         list.takes row {{ border-bottom: 1px solid alpha({ink}, 0.08); padding: 6px 8px; }}
         .small button {{ min-height: 0; padding: 3px 10px; font-size: 13px; }}
         button.sentence {{ padding: 6px 10px; font-weight: normal; border-color: alpha({ink}, 0.08); }}
         button.sentence.copied {{ border-color: alpha({ink}, 0.6); background: alpha({ink}, 0.12); }}
         notebook {{ border: none; }}
         notebook > header, notebook > stack {{ background: {ground}; }}
         notebook > header {{ border-bottom: 1px solid alpha({ink}, 0.10); }}
         notebook > header tab {{ padding: 6px 12px; border: none; border-bottom: 2px solid transparent; background: none; }}
         notebook > header tab label {{ color: {muted}; }}
         notebook > header tab:hover label {{ color: {ink}; }}
         notebook > header tab:checked {{ border-bottom-color: {ink}; }}
         notebook > header tab:checked label {{ color: {ink}; font-weight: 600; }}
         scrollbar {{ background: transparent; border: none; }}
         separator {{ background: alpha({ink}, 0.10); min-width: 1px; min-height: 1px; }}
         .number {{ color: {ink}; font-family: monospace; font-size: 22px; font-weight: 600; }}",
        ground = t.ground,
        ink = t.ink,
        muted = t.muted,
        raised = t.raised,
        accent = t.accent,
        warn = t.warn,
        ok = t.ok,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    const ORMUS_SUN: &str = "# Ormus Aurum\nmode = \"dark\"\naccent    = \"#FFD700\"\nbackground = \"#090A16\"\nforeground = \"#F5E6C8\"\ndark_foreground = \"#8A7434\"\nred = \"#CC6633\"\ngreen = \"#5A9A7A\"\nbright_green = \"#7ABB9A\"\nhyprland_active_border = \"rgba(FFD700ff) 45deg\"\n";

    #[test]
    fn desktop_colors_fill_the_roles() {
        let t = from_map(&parse(ORMUS_SUN));
        assert_eq!(t.ground, "#090A16");
        assert_eq!(t.accent, "#FFD700");
        assert_eq!(t.ok, "#7ABB9A");
        assert_eq!(t.raised, "#141318"); // absent key keeps the built-in
    }

    #[test]
    fn no_file_means_the_built_in_palette() {
        let t = from_map(&HashMap::new());
        assert_eq!(t.ground, "#0B0B0D");
        assert_eq!(t.accent, "#D29E3D");
    }

    #[test]
    fn css_carries_the_accent_once_for_the_checked_tone() {
        let css = css(&from_map(&parse(ORMUS_SUN)));
        assert_eq!(css.matches("#FFD700").count(), 1);
        assert!(css.contains("button:checked { background: #FFD700"));
        // every other chosen control reads in ink or the muted wash, never gold
        assert!(css.contains("button.quiet:checked { background: #F5E6C8"));
        assert!(css.contains("switch:checked { background: #8A7434"));
    }

    #[test]
    fn borders_follow_the_desktop_ink_not_a_fixed_color() {
        // A theme switch must not leave a fixed grey line: every border and divider is the ink
        // at a low alpha.
        let t = from_map(&parse(ORMUS_SUN));
        let css = css(&t);
        let borders: Vec<&str> = css
            .split(['{', '}', ';'])
            .map(str::trim)
            .filter(|d| d.starts_with("border") && !d.starts_with("border-radius"))
            .filter(|d| !d.contains("transparent") && !d.contains("none"))
            .collect();
        assert!(borders.len() >= 5, "{borders:?}");
        for d in &borders {
            assert!(d.contains(&t.ink), "a border not in the ink: {d}");
        }
        let separator = css.split("separator {").nth(1).unwrap();
        assert!(separator.split('}').next().unwrap().contains(&t.ink));
    }

    #[test]
    fn a_checked_button_label_is_not_the_button_color() {
        // label {{ color: ink }} also matched the label inside a button, so a quiet checked
        // button (ink background) drew its word in ink: blank.
        let css = css(&from_map(&parse(ORMUS_SUN)));
        assert!(css.contains("button:checked label { color: #090A16"));
    }
}
