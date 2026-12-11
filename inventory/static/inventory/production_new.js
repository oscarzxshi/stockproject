document.addEventListener("DOMContentLoaded", function () {
    const rows = document.getElementById("step-rows");
    const template = document.getElementById("empty-step-template");
    const total = document.querySelector("[name='steps-TOTAL_FORMS']");
    if (!rows || !template || !total) return;

    document.getElementById("add-step").addEventListener("click", function () {
        const index = parseInt(total.value, 10);
        const wrapper = document.createElement("div");
        wrapper.innerHTML = template.innerHTML.replace(/__prefix__/g, index);
        rows.appendChild(wrapper.firstElementChild);
        total.value = index + 1;
    });
});