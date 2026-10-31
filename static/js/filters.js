// Product list filters. The "More filters" panel is a native <details> element: it works
// without JavaScript and starts closed on every screen unless a filter in it is in use.
// On wide screens the filters sit in a sidebar with room to spare, so open the panel there.
// The width matches the .catalog breakpoint in main.css.
if (window.matchMedia("(min-width: 60rem)").matches) {
  for (const panel of document.querySelectorAll("details.filters")) {
    panel.open = true;
  }
}
