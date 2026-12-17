document.addEventListener("DOMContentLoaded", function () {
    const box = document.getElementById("stage-actions");
    const badge = document.getElementById("stage-status");
    const history = document.getElementById("stage-history");
    const errorBox = document.getElementById("stage-error");
    const carrierBox = document.getElementById("carrier-form");
    const carrierText = document.getElementById("carrier-summary");
    const carrierInput = document.getElementById("carrier-name");
    const trackingInput = document.getElementById("tracking-number");
    if (!box) return;

    function setButtonsDisabled(disabled) {
        box.querySelectorAll("button").forEach(function (b) { b.disabled = disabled; });
    }

    function showError(message) {
        errorBox.textContent = message;
        errorBox.classList.remove("d-none");
        setButtonsDisabled(false);
    }

    // The carrier fields only matter while "Hand to carrier" is on offer.
    function syncCarrierBox(actions) {
        if (!carrierBox) return;
        const handingOver = actions.some(function (a) { return a.status === "DISPATCHED"; });
        carrierBox.classList.toggle("d-none", !handingOver);
    }

    function renderSteps(steps) {
        const list = document.getElementById("stage-steps");
        if (!list) return;
        list.innerHTML = "";
        steps.forEach(function (step, i) {
            const item = document.createElement("li");
            item.className = "step step-" + step.state;
            const dot = document.createElement("span");
            dot.className = "step-dot";
            dot.textContent = step.state === "done" ? "\u2713" : String(i + 1);
            const label = document.createElement("span");
            label.className = "step-label";
            label.textContent = step.label;
            item.appendChild(dot);
            item.appendChild(label);
            list.appendChild(item);
        });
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
        syncCarrierBox(actions);
    }

    box.addEventListener("click", function (event) {
        const button = event.target.closest("button[data-status]");
        if (!button) return;

        errorBox.classList.add("d-none");
        setButtonsDisabled(true);

        const payload = { status: button.dataset.status };
        // Only sales have carrier fields; transfers leave them out.
        if (payload.status === "DISPATCHED" && carrierInput) {
            payload.carrier_name = carrierInput.value;
            payload.tracking_number = trackingInput.value;
        }

        fetch(box.dataset.url, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": box.dataset.csrf },
            body: JSON.stringify(payload),
        })
            .then(function (response) {
                return response.text().then(function (text) {
                    let data = {};
                    try { data = JSON.parse(text); } catch (e) { /* not JSON */ }
                    return { ok: response.ok, status: response.status, data: data };
                });
            })
            .then(function (result) {
                if (!result.ok) {
                    return showError(result.data.error ||
                        (result.status === 403
                            ? "Request blocked (403). Reload the page and try again."
                            : "Server error (" + result.status + "). Check the terminal."));
                }

                badge.textContent = result.data.label;
                badge.className = "badge fs-6 " + result.data.badge_class;
                if (carrierText && result.data.carrier) carrierText.textContent = result.data.carrier;
                renderSteps(result.data.steps);
                renderActions(result.data.actions);

                const item = document.createElement("li");
                item.className = "list-group-item";
                item.textContent = result.data.event;
                history.appendChild(item);
            })
            .catch(function () { showError("Could not reach the server."); });
    });
});
