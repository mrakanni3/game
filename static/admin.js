const tournament = window.adminTournament || { teams: [], badges: {} };
const countSelect = document.getElementById("team-count");
const teamHost = document.getElementById("team-inputs");
const uploadNote = document.getElementById("upload-note");

function makeBadgePreview(teamName, url) {
  const preview = document.createElement("span");
  preview.className = "team-badge admin-preview";
  preview.setAttribute("aria-hidden", "true");
  if (url) {
    const image = document.createElement("img");
    image.src = url;
    image.alt = "";
    image.addEventListener("error", () => image.remove(), { once: true });
    preview.append(image);
  } else {
    const initials = document.createElement("span");
    initials.textContent = teamName.trim().split(/\s+/).slice(0, 2).map(part => part[0] || "").join("").toUpperCase() || "FC";
    preview.append(initials);
  }
  return preview;
}

function buildTeamRow(index, currentValue) {
  const row = document.createElement("div");
  row.className = "team-editor-row";

  const savedName = tournament.teams[index - 1] || "";
  const nameInput = document.createElement("input");
  nameInput.type = "text";
  nameInput.name = `team${index}`;
  nameInput.maxLength = 80;
  nameInput.required = true;
  nameInput.autocomplete = "off";
  nameInput.placeholder = `Enter team ${String(index).padStart(2, "0")}`;
  nameInput.value = currentValue ?? savedName;

  const number = document.createElement("span");
  number.className = "team-editor-number";
  number.textContent = String(index).padStart(2, "0");

  const nameField = document.createElement("label");
  nameField.className = "team-name-field";
  nameField.append(number, nameInput);

  const initialUrl = tournament.badges[nameInput.value] || "";
  const badgePreview = makeBadgePreview(nameInput.value || savedName, initialUrl);
  const badgeLabel = document.createElement("label");
  badgeLabel.className = "badge-file-field";
  const badgeInput = document.createElement("input");
  badgeInput.type = "file";
  badgeInput.name = `badge${index}`;
  badgeInput.accept = ".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp";
  badgeInput.setAttribute("aria-label", `Upload badge for team ${index}`);
  const chooseLabel = document.createElement("span");
  chooseLabel.className = "badge-file-label";
  chooseLabel.textContent = initialUrl ? "Replace badge" : "Add badge";
  badgeLabel.append(badgePreview, badgeInput, chooseLabel);

  nameInput.addEventListener("input", () => {
    const oldPreview = row.querySelector(".admin-preview");
    oldPreview.replaceWith(makeBadgePreview(nameInput.value, tournament.badges[nameInput.value] || ""));
  });
  badgeInput.addEventListener("change", () => {
    const file = badgeInput.files?.[0];
    if (!file) return;
    const previousPreview = row.querySelector(".admin-preview");
    previousPreview.replaceWith(makeBadgePreview(nameInput.value, URL.createObjectURL(file)));
    chooseLabel.textContent = file.name;
    uploadNote.textContent = `${file.name} selected. Maximum file size: 2 MB.`;
  });

  row.append(nameField, badgeLabel);
  return row;
}

function renderTeamRows(preservedValues = []) {
  const count = Number(countSelect.value);
  teamHost.replaceChildren(...Array.from({ length: count }, (_value, offset) => buildTeamRow(offset + 1, preservedValues[offset])));
}

countSelect.addEventListener("change", () => {
  const values = [...teamHost.querySelectorAll('input[name^="team"]')].map(input => input.value);
  renderTeamRows(values);
});
renderTeamRows();

const resetDialog = document.getElementById("reset-dialog");
document.getElementById("open-reset").addEventListener("click", () => resetDialog.showModal());
document.getElementById("cancel-reset").addEventListener("click", () => resetDialog.close());
resetDialog.addEventListener("click", event => {
  if (event.target === resetDialog) resetDialog.close();
});