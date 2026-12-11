document.addEventListener("DOMContentLoaded", function () {
    const box = document.getElementById("transfer-actions");
    const badge = document.getElementById("transfer-status");
    const history = document.getElementById("transfer-history");
    const errorBox = document.getElementById("transfer-error");
    if (!box) return;

    function setButtonsDisabled(disabled) {
        box.querySelectorAll("button").forEach(function (b) { b.disabled = disabled; });
    }

    function showError(message) {
        errorBox.textContent = message;
        errorBox.classList.remove("d-none");
        setButtonsDisabled(false);
    }

    function renderActions(actions) {
        box.innerHTML = "";
        actions.forEach(function (a) {
            const button = document.createElement("button");
            button.type = "button";
            button.dataset.status = a.status;
            button.textContent = a.label;
            button.className = "btn " + (a.status === "CANCELLED" ? "btn-outline-danger" : "btn-primary");
            box.appendChild(button);
        });
    }

    box.addEventListener("click", function (event) {
        const button = event.target.closest("button[data-status]");
        if (!button) return;

        errorBox.classList.add("d-none");
        setButtonsDisabled(true);

        fetch(box.dataset.url, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": box.dataset.csrf },
            body: JSON.stringify({ status: button.dataset.status }),
        })
            .then(function (response) {
                return response.json().then(function (data) { return { ok: response.ok, data: data }; });
            })
            .then(function (result) {
                if (!result.ok) return showError(result.data.error);

                badge.textContent = result.data.label;
                badge.className = "badge fs-6 " + result.data.badge_class;
                renderActions(result.data.actions);

                const item = document.createElement("li");
                item.className = "list-group-item";
                item.textContent = result.data.event;
                history.appendChild(item);
            })
            .catch(function () { showError("Something went wrong, please try again."); });
    });
});