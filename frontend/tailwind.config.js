/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#F6F6F4",
        surface: "#FFFFFF",
        hairline: "#E4E4DF",
        ink: {
          primary: "#141413",
          secondary: "#64645F",
        },
        pass: {
          DEFAULT: "#047857",
          bg: "#ECFDF5",
          border: "#A7F3D0",
        },
        fail: {
          DEFAULT: "#BE123C",
          bg: "#FFF1F2",
          border: "#FECDD3",
        },
        learn: {
          DEFAULT: "#B45309",
          bg: "#FFFBEB",
          border: "#FDE68A",
        },
        xfer: {
          DEFAULT: "#1D4ED8",
          bg: "#EFF6FF",
          border: "#BFDBFE",
        },
      },
      fontFamily: {
        sans: ["Inter", "-apple-system", "BlinkMacSystemFont", "Segoe UI", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};
