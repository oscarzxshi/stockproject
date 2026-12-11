document.addEventListener("DOMContentLoaded", function () {
    const results = document.getElementById("results");
    if (!results) return;

    results.addEventListener("click", function (event) {
        if (event.target.closest("a, button")) return;
        const row = event.target.closest(".clickable-row");
        if (row) window.location.href = row.dataset.href;
    });
});