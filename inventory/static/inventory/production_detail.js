document.addEventListener("DOMContentLoaded", function () {
    const panel = document.getElementById("batch-actions");
    if (!panel) return;
    const errorBox = document.getElementById("batch-error");

    function setDisabled(disabled) {
        panel.querySelectorAll("button").forEach(function (b) { b.disabled = disabled; });
    }

    function showError(message) {
        errorBox.textContent = message;
        errorBox.classList.remove("d-none");
        setDisabled(false);
    }

    panel.addEventListener("click", function (event) {
        const button = event.target.closest("button[data-action]");
        if (!button) return;

        const action = button.dataset.action;
        if (action === "cancel" && !confirm("Cancel this batch? Nothing has been added to stock yet.")) return;

        errorBox.classList.add("d-none");

        let quantities = null;
        if (action === "receive") {
            quantities = {};
            const inputs = panel.querySelectorAll(".return-qty");
            for (let i = 0; i < inputs.length; i++) {
                if (inputs[i].value === "") return showError("Fill in a quantity for every variant.");
                quantities[inputs[i].dataset.line] = parseInt(inputs[i].value, 10);
            }
        }

        setDisabled(true);

        fetch(panel.dataset.url, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": panel.dataset.csrf },
            body: JSON.stringify({ action: action, quantities: quantities }),
        })
            .then(function (response) {
                return response.text().then(function (text) {
                    let data = {};
                    try { data = JSON.parse(text); } catch (e) { /* not JSON */ }
                    return { ok: response.ok, status: response.status, data: data };
                });
            })
            .then(function (result) {
                if (result.ok) return window.location.reload();
                showError(result.data.error || "Server error (" + result.status + "). Check the terminal.");
            })
            .catch(function () { showError("Could not reach the server."); });
    });
});