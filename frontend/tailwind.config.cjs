module.exports = {
    content: ["../templates/**/*.html", "../static/*.js"],
    plugins: [require("daisyui")],
    daisyui: { themes: ["light", "winter"], logs: false },
};
