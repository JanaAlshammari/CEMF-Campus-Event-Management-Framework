// Theme set-up, loaded in <head> right after the Tailwind CDN script on every page:
// 1. Tailwind colours point at the CSS variables in /css/theme.css (light + dark values).
// 2. The saved Light/Dark choice (or the device setting) is applied before the page is
//    drawn, so there is no flash of the wrong theme.

(() => {
  const channels = (name) => `rgb(var(--${name}) / <alpha-value>)`;
  const scale = (family, steps) =>
    Object.fromEntries(steps.map((step) => [step, channels(`${family}-${step}`)]));
  const STEPS = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950];
  const STATUS_STEPS = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900];

  tailwind.config = {
    darkMode: "class",
    theme: {
      extend: {
        colors: {
          surface: channels("surface"),
          slate: scale("slate", STEPS),
          brand: scale("brand", STEPS),
          "on-brand": channels("on-brand"),
          accent: channels("accent"),
          "on-accent": channels("on-accent"),
          red: scale("red", STATUS_STEPS),
          green: scale("green", STATUS_STEPS),
          amber: scale("amber", STATUS_STEPS),
        },
        fontFamily: {
          sans: ['"Plus Jakarta Sans"', '"IBM Plex Sans Arabic"', "ui-sans-serif", "system-ui", "sans-serif"],
        },
      },
    },
  };
})();

const cemfTheme = (() => {
  const KEY = "cemf.theme";

  function saved() {
    try {
      const value = localStorage.getItem(KEY);
      return value === "dark" || value === "light" ? value : null;
    } catch {
      return null; // storage blocked: fall back to the device setting
    }
  }

  function current() {
    return document.documentElement.classList.contains("dark") ? "dark" : "light";
  }

  function apply(theme) {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }

  function set(theme) {
    apply(theme);
    try {
      localStorage.setItem(KEY, theme);
    } catch {
      /* the choice still applies to this page */
    }
    document.dispatchEvent(new CustomEvent("cemf:themechange", { detail: { theme } }));
  }

  function toggle() {
    set(current() === "dark" ? "light" : "dark");
  }

  const prefersDark = window.matchMedia?.("(prefers-color-scheme: dark)");
  apply(saved() ?? (prefersDark?.matches ? "dark" : "light"));
  // Follow the device setting live until the user picks a theme themselves.
  prefersDark?.addEventListener?.("change", (e) => {
    if (!saved()) apply(e.matches ? "dark" : "light");
  });

  return { current, set, toggle };
})();
