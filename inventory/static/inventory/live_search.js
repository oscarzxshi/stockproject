document.addEventListener("DOMContentLoaded", function () {
    const form = document.querySelector("form[data-live-search]");
    const target = document.getElementById("results");
    if (!form || !target) return;

    let timer, controller;

    function run() {
        const params = new URLSearchParams(new FormData(form));
        Array.from(params.keys()).forEach(function (key) {
            if (!params.get(key)) params.delete(key);
        });
        const url = location.pathname + "?" + params.toString();

        if (controller) controller.abort();
        controller = new AbortController();

        fetch(url, { signal: controller.signal })
            .then(function (response) { return response.text(); })
            .then(function (html) {
                const doc = new DOMParser().parseFromString(html, "text/html");
                const fresh = doc.getElementById("results");
                if (!fresh) return;
                target.innerHTML = fresh.innerHTML;
                history.replaceState(null, "", url);
            })
            .catch(function (error) {
                if (error.name !== "AbortError") console.error(error);
            });
    }

    form.addEventListener("input", function () {
        clearTimeout(timer);
        timer = setTimeout(run, 250);
    });
    form.addEventListener("submit", function (event) {
        event.preventDefault();
        run();
    });
});