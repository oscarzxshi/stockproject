document.addEventListener("DOMContentLoaded", function () {
    const dataEl = document.getElementById("chart-data");
    if (!dataEl || typeof Chart === "undefined") return;
    const data = JSON.parse(dataEl.textContent);
    Chart.defaults.font.family = '"Inter", system-ui, -apple-system, "Segoe UI", sans-serif';
    Chart.defaults.color = "#6c7684";

    const DELIVERY = "#0d6efd";
    const PICKUP = "#20c997";
    const whole = { beginAtZero: true, ticks: { precision: 0 } };

    function stacked(canvasId, labels, delivery, pickup, horizontal) {
        const canvas = document.getElementById(canvasId);
        if (!canvas) return;
        new Chart(canvas, {
            type: "bar",
            data: {
                labels: labels,
                datasets: [
                    { label: "Third-party delivery", data: delivery, backgroundColor: DELIVERY },
                    { label: "Customer pickup", data: pickup, backgroundColor: PICKUP },
                ],
            },
            options: {
                indexAxis: horizontal ? "y" : "x",
                plugins: { legend: { position: "bottom" } },
                scales: { x: { stacked: true, ticks: { precision: 0 } }, y: { stacked: true, ticks: { precision: 0 } } },
            },
        });
    }

    stacked("chart-weekly", data.weekly.labels, data.weekly.delivery, data.weekly.pickup, false);
    stacked("chart-open", data.open.labels, data.open.delivery, data.open.pickup, false);

    const top = document.getElementById("chart-top");
    if (top) {
        new Chart(top, {
            type: "bar",
            data: { labels: data.top.labels, datasets: [{ label: "Units", data: data.top.units, backgroundColor: DELIVERY }] },
            options: { indexAxis: "y", plugins: { legend: { display: false } }, scales: { x: whole } },
        });
    }
});
