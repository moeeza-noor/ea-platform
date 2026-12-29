/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: "#050b1f", 900: "#08112b", 850: "#0b1736", 800: "#0f1d44", 700: "#16275a", 600: "#22367a" },
        accent: { DEFAULT: "#6c7bff", 400: "#8a96ff", 300: "#aab3ff", 600: "#5160f0" },
        cyanx: "#38d6f5",
      },
      fontFamily: { sans: ["Inter", "ui-sans-serif", "system-ui", "Segoe UI", "Roboto", "sans-serif"] },
      boxShadow: { glow: "0 0 0 1px rgba(108,123,255,.25), 0 8px 30px -12px rgba(56,90,255,.45)" },
    },
  },
  plugins: [],
};
