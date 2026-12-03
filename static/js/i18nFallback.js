// gettext/ngettext are globals defined by Django's JavaScript catalog (/jsi18n/, loaded in base.html).
// If that script failed to load (network error, blocker, crawler skipping resources), fall back to
// the untranslated French source strings instead of crashing with "gettext is not defined".
// Must be imported first in every bundle entry point that relies on these globals.
if (typeof window.gettext !== 'function') {
  window.gettext = (msgid) => msgid
}

if (typeof window.ngettext !== 'function') {
  // French plural rule (source language): 0 and 1 are singular.
  window.ngettext = (singular, plural, count) => (count > 1 ? plural : singular)
}
