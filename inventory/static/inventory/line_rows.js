document.addEventListener("DOMContentLoaded", function () {
    const rows = document.getElementById("line-rows");
    const template = document.getElementById("empty-line-template");
    const total = document.querySelector("[name='lines-TOTAL_FORMS']");
    if (!rows || !template || !total) return;

    function lineRows() {
        return rows.querySelectorAll(".line-row");
    }

    function refresh() {
        // renumber so the indexes run 0..n-1 with no gaps
        lineRows().forEach(function (row, i) {
            row.querySelectorAll("[name]").forEach(function (el) {
                el.name = el.name.replace(/lines-\d+-/, "lines-" + i + "-");
                if (el.id) el.id = el.id.replace(/id_lines-\d+-/, "id_lines-" + i + "-");
            });
        });
        total.value = lineRows().length;

        // the last remaining row can't be removed
        const onlyOne = lineRows().length === 1;
        rows.querySelectorAll(".remove-line").forEach(function (b) { b.disabled = onlyOne; });
    }

    document.getElementById("add-line").addEventListener("click", function () {
        const index = lineRows().length;
        const wrapper = document.createElement("div");
        wrapper.innerHTML = template.innerHTML.replace(/__prefix__/g, index);
        const row = wrapper.firstElementChild;
        rows.appendChild(row);
        if (window.initVariantSearch) window.initVariantSearch(row);
        refresh();
    });

    rows.addEventListener("click", function (event) {
        const button = event.target.closest(".remove-line");
        if (!button || lineRows().length === 1) return;
        button.closest(".line-row").remove();
        refresh();
    });

    refresh();
});