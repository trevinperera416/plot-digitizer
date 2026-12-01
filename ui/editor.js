export default function ({ parentElement, data, setTriggerValue }) {
    const panel = parentElement.querySelector(".coordinate-editor");
    if (!panel.firstChild) {
        const table = document.createElement("table");
        table.setAttribute("aria-label", "Editable coordinates for the active dataset");
        const header = table.createTHead().insertRow();
        for (const label of ["Point", "X", "Y"]) {
            const cell = document.createElement("th");
            cell.scope = "col";
            cell.textContent = label;
            header.append(cell);
        }
        table.createTBody();
        panel.append(table);
    }

    const table = panel.firstChild;
    const header = table.tHead.rows[0];
    header.cells[1].textContent = data.labels[0];
    header.cells[2].textContent = data.labels[1];
    const body = table.tBodies[0];
    while (body.rows.length > data.rows.length) body.deleteRow(-1);
    for (const [rowIndex, values] of data.rows.entries()) {
        const row = body.rows[rowIndex] || body.insertRow();
        if (!row.cells.length) row.insertCell().textContent = rowIndex + 1;
        for (const [axis, value] of values.entries()) {
            let input = row.cells[axis + 1]?.firstChild;
            if (!input) {
                input = document.createElement("input");
                input.type = "text";
                input.inputMode = "decimal";
                input.spellcheck = false;
                row.insertCell().append(input);
            }
            input.dataset.raw = value;
            input.title = value;
            input.setAttribute("aria-label", `Point ${rowIndex + 1}, ${data.labels[axis]}`);
            if (parentElement.activeElement !== input) input.value = formatCoordinate(value);
            input.onfocus = () => {
                input.value = input.dataset.raw;
                input.select();
            };
            input.onchange = () => {
                if (input.value !== input.dataset.raw) {
                    setTriggerValue("edit", { row: rowIndex, axis, value: input.value });
                }
            };
            input.onblur = () => { input.value = formatCoordinate(input.dataset.raw); };
            input.onkeydown = (event) => {
                if (event.key === "Enter") {
                    event.preventDefault();
                    input.blur();
                } else if (event.key === "Escape") {
                    input.value = input.dataset.raw;
                    input.blur();
                }
            };
        }
    }
}

function formatCoordinate(raw) {
    const value = Number(raw);
    return value !== 0 && (Math.abs(value) < .0005 || Math.abs(value) >= 1e7)
        ? value.toExponential(3) : value.toFixed(3);
}
