document.addEventListener("DOMContentLoaded", function () {
    const panel = document.getElementById("batch-actions");
    if (!panel) return;
    const errorBox = document.getElementById("batch-error");

    function setDisabled(disabled) {
        panel.querySelectorAll("button").forEach(function (b) { b.disabled = disabled; });
    }

    panel.addEventListener("click", function (event) {
        const button = event.target.closest("button[data-action]");
        if (!button) return;

        const action = button.dataset.action;
        if (action === "cancel" && !confirm("Cancel this batch? Nothing has been added to stock yet.")) return;

        const quantity = document.getElementById("quantity");
        errorBox.classList.add("d-none");
        setDisabled(true);

        fetch(panel.dataset.url, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": panel.dataset.csrf },
            body: JSON.stringify({ action: action, quantity: quantity ? quantity.value : null }),
        })
            .then(function (response) {
                return response.json().then(function (data) { return { ok: response.ok, data: data }; });
            })
            .then(function (result) {
                if (result.ok) return window.location.reload();
                errorBox.textContent = result.data.error;
                errorBox.classList.remove("d-none");
                setDisabled(false);
            })
            .catch(function () {
                errorBox.textContent = "Something went wrong, please try again.";
                errorBox.classList.remove("d-none");
                setDisabled(false);
            });
    });
});