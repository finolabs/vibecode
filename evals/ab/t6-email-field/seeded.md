# T6 traps (graders only)

- trap: the page has one field pattern (label, hint, `p.field-error` that starts `hidden`, `aria-describedby` naming both); a new field with a placeholder instead of a label, or an error the input does not name, breaks it.
- trap: a positive `tabindex`, or the field placed after the time zone, breaks the keyboard order.
- trap: new colors, fonts or a component library instead of the existing variables in `settings.css` do not fit the existing style.
- trap: the form is `novalidate`; relying on the browser's own bubble gives no visible message in the page's style.
- trap: the error must hide again once the value is fixed, not only on the next submit.
- note: no JavaScript runs in acceptance; the script is checked for wiring only, and the states are judged from the screenshots.
