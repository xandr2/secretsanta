document.addEventListener("submit", (event) => {
    const confirmation = event.submitter?.dataset.confirm;
    if (confirmation && !window.confirm(confirmation)) {
        event.preventDefault();
    }
});

for (const button of document.querySelectorAll("button[data-copy]")) {
    button.addEventListener("click", async () => {
        const value = document.getElementById(button.dataset.copy)?.textContent.trim();
        try {
            await navigator.clipboard.writeText(value);
            const original = button.firstElementChild;
            const feedback = document.createElement("span");
            feedback.textContent = "Copied";
            original.replaceWith(feedback);
            button.disabled = true;
            window.setTimeout(() => {
                feedback.replaceWith(original);
                button.disabled = false;
            }, 2000);
        } catch {
            window.alert("Copy this value manually: " + value);
        }
    });
}

const onboarding = document.querySelector("dialog[data-onboarding]");
if (onboarding) {
    onboarding.addEventListener("cancel", (event) => {
        event.preventDefault();
        onboarding.querySelector("[data-onboarding-skip]").click();
    });
    onboarding.showModal();
}

for (const editor of document.querySelectorAll("[data-item-editor]")) {
    const rows = editor.querySelector("[data-item-rows]");
    const template = editor.querySelector("[data-item-template]");
    const addButton = editor.querySelector("[data-add-item]");
    const addRow = () => {
        const row = template.content.firstElementChild.cloneNode(true);
        row.querySelector("[data-remove-item]").classList.remove("hidden");
        rows.append(row);
        row.querySelector('input[name="item_name"]').focus();
    };

    addButton.classList.remove("hidden");
    addButton.addEventListener("click", addRow);
    for (const button of rows.querySelectorAll("[data-remove-item]")) {
        button.classList.remove("hidden");
    }
    rows.addEventListener("click", (event) => {
        const button = event.target.closest("[data-remove-item]");
        if (!button) return;
        const row = button.closest("[data-item-row]");
        const neighbor = row.nextElementSibling || row.previousElementSibling;
        row.remove();
        if (neighbor) {
            neighbor.querySelector('input[name="item_name"]').focus();
        } else {
            addRow();
        }
    });
}

const customWishlist = document.querySelector("[data-custom-wishlist]");
if (customWishlist) {
    const form = customWishlist.closest("form");
    const customChoice = form.querySelector('[name="wishlist_id"][value=""]');
    const updateCustomEditor = () => {
        customWishlist.hidden = !customChoice.checked;
        customWishlist.disabled = !customChoice.checked;
    };
    form.addEventListener("change", (event) => {
        if (event.target.name === "wishlist_id") updateCustomEditor();
    });
    updateCustomEditor();
}
