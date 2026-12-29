// Runs before first paint so that the stored theme applies without a flash.
(function applyStoredTheme() {
  var theme = null;
  try {
    theme = localStorage.getItem('rixxai.theme');
  } catch (error) {
    theme = null;
  }
  if (theme !== 'light' && theme !== 'dark') {
    theme = window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  }
  document.documentElement.dataset.theme = theme;
})();
