document.addEventListener("DOMContentLoaded", function () {
    const addButton = document.getElementById("add-variant");
    const rowsContainer = document.getElementById("variant-rows");
    const emptyFormTemplate = document.getElementById("empty-form-template");
    const totalFormsInput = document.querySelector("[name='variants-TOTAL_FORMS']");
    if (!addButton || !rowsContainer || !emptyFormTemplate || !totalFormsInput) return;

    addButton.addEventListener("click", function () {
        const formIndex = parseInt(totalFormsInput.value, 10);
        const wrapper = document.createElement("div");
        wrapper.innerHTML = emptyFormTemplate.innerHTML.replace(/__prefix__/g, formIndex);
        rowsContainer.appendChild(wrapper.firstElementChild);
        totalFormsInput.value = formIndex + 1;
    });
});