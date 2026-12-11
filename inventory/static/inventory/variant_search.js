(function () {
    function initPicker(box) {
        if (box.dataset.ready) return;
        box.dataset.ready = "1";

        const text = box.querySelector("input[type=text]");
        const hidden = box.querySelector("input[type=hidden]");
        const list = box.querySelector(".variant-results");
        let timer, controller, active = -1;

        function close() {
            list.classList.add("d-none");
            list.innerHTML = "";
            active = -1;
        }

        function choose(item) {
            hidden.value = item.dataset.id;
            text.value = item.dataset.label;
            close();
            hidden.dispatchEvent(new Event("change", { bubbles: true }));
        }

        function render(results) {
            list.innerHTML = "";
            if (!results.length) {
                const empty = document.createElement("div");
                empty.className = "list-group-item text-muted small";
                empty.textContent = "No matches";
                list.appendChild(empty);
            }
            results.forEach(function (r) {
                const item = document.createElement("button");
                item.type = "button";
                item.className = "list-group-item list-group-item-action";
                item.dataset.id = r.id;
                item.dataset.label = r.label;

                const name = document.createElement("span");
                name.textContent = r.label;
                const sku = document.createElement("small");
                sku.className = "text-muted ms-2";
                sku.textContent = r.sku;

                item.append(name, sku);
                list.appendChild(item);
            });
            list.classList.remove("d-none");
            active = -1;
        }

        function search() {
            if (controller) controller.abort();
            controller = new AbortController();
            fetch(box.dataset.url + "?q=" + encodeURIComponent(text.value), { signal: controller.signal })
                .then(function (response) { return response.ok ? response.json() : Promise.reject(); })
                .then(function (data) { render(data.results); })
                .catch(function (error) {
                    if (!error || error.name !== "AbortError") close();
                });
        }

        text.addEventListener("input", function () {
            hidden.value = "";
            clearTimeout(timer);
            timer = setTimeout(search, 200);
        });

        text.addEventListener("focus", function () {
            text.select();
            if (!hidden.value) search();
        });

        text.addEventListener("blur", function () {
            close();
            if (!hidden.value) text.value = "";
        });

        text.addEventListener("keydown", function (event) {
            const items = list.querySelectorAll("[data-id]");
            if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                if (!items.length) return;
                event.preventDefault();
                if (event.key === "ArrowDown") active = (active + 1) % items.length;
                else active = active <= 0 ? items.length - 1 : active - 1;
                items.forEach(function (item, i) { item.classList.toggle("active", i === active); });
            } else if (event.key === "Enter" && active >= 0) {
                event.preventDefault();
                choose(items[active]);
            } else if (event.key === "Escape") {
                close();
            }
        });

        list.addEventListener("mousedown", function (event) {
            const item = event.target.closest("[data-id]");
            if (!item) return;
            event.preventDefault();
            choose(item);
        });
    }

    window.initVariantSearch = function (root) {
        (root || document).querySelectorAll(".variant-search").forEach(function (box) {
            if (box.closest("[data-template]")) return;
            initPicker(box);
        });
    };

    document.addEventListener("DOMContentLoaded", function () { window.initVariantSearch(); });
})();