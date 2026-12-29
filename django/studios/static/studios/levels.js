// Rakamla puan verirken aynı üyenin bir sonraki ölçütüne geç.
for (const grid of document.querySelectorAll(".scoregrid")) {
  const fields = [...grid.querySelectorAll("fieldset.levels")];
  const column = cell => fields.filter(f => f.closest("td").cellIndex === cell.cellIndex);
  grid.addEventListener("keydown", event => {
    if (event.ctrlKey || event.altKey || event.metaKey || event.repeat || !/^[0-4]$/.test(event.key)) return;
    const field = event.target.closest("fieldset.levels");
    if (!field || field.disabled) return;
    event.preventDefault();
    const list = column(field.closest("td"));
    const button = field.querySelector('input[value="' + event.key + '"]');
    button.click();
    const next = list[list.indexOf(field) + 1];
    (next?.querySelector("input:checked") || next?.querySelector("input") || button).focus();
  });

  for (const preview of grid.querySelectorAll("[data-preview]")) {
    const cell = preview.closest("td");
    const absent = grid.tHead.rows[0].cells[cell.cellIndex].querySelector("input[type=checkbox]");
    const list = column(cell);
    const update = () => {
      const picks = list.map(f => f.querySelector("input:checked"));
      const value = picks.every(Boolean) ? picks.reduce((sum, pick, i) =>
        sum + Number(pick.value) * Number(list[i].dataset.weight) / 4, 0) : null;
      preview.textContent = absent?.checked ? "Katılmadı" :
        value === null ? "–" : value.toLocaleString("tr-TR", {maximumFractionDigits: 1});
    };
    grid.addEventListener("change", update);
    update();
  }
}
