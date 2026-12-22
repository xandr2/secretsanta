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
