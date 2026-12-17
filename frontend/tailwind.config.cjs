module.exports = {
    content: ["../templates/**/*.html", "../static/*.js"],
    theme: {
        extend: {
            fontFamily: {
                display: ["Georgia", "Cambria", "serif"],
            },
        },
    },
    plugins: [require("daisyui")],
    daisyui: {
        themes: [
            {
                evergreen: {
                    "color-scheme": "light",
                    "primary": "#244a3b",
                    "primary-content": "#ffffff",
                    "secondary": "#794038",
                    "accent": "#bf7548",
                    "neutral": "#253b32",
                    "base-100": "#fffefa",
                    "base-200": "#f4f2ea",
                    "base-300": "#e4e4d9",
                    "base-content": "#222d27",
                    "info": "#d9e8ef",
                    "success": "#dcebdd",
                    "warning": "#f6e6ca",
                    "error": "#f1d8d3",
                    "--rounded-box": "1rem",
                    "--rounded-btn": "0.625rem",
                    "--animation-btn": "0.12s",
                },
            },
        ],
        logs: false,
    },
};
