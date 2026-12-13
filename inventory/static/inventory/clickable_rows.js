document.addEventListener("click", function (event) {
    const row = event.target.closest("tr[data-href]");
    if (!row) return;

    // let real links, buttons and form controls do their own thing
    if (event.target.closest("a, button, input, select, textarea, label")) return;
    // don't navigate when the user is selecting text
    if (window.getSelection().toString()) return;

    if (event.metaKey || event.ctrlKey) {
        window.open(row.dataset.href, "_blank");
    } else {
        window.location.href = row.dataset.href;
    }
});