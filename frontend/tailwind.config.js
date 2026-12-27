/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        navy: {
          950: "#070B14",
          900: "#0B1120",
          850: "#0F172A",
          800: "#141E33",
          700: "#1E293B",
          600: "#334155",
        },
        electric: "#2563EB",
        violetai: "#7C3AED",
        cyans: "#06B6D4",
        emeraldok: "#10B981",
      },
      fontFamily: {
        sans: ["Inter", "Segoe UI", "Nirmala UI", "system-ui", "sans-serif"],
      },
    },
  },
  plugins: [],
};

