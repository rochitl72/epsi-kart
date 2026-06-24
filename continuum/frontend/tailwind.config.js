/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#0a0e1a",
        panel: "#10162a",
        line: "#1f2740",
        accent: "#34e0a1",
        accent2: "#7c83fb",
      },
    },
  },
  plugins: [],
};
