/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        navy: {
          DEFAULT: '#1b2533',
          hover: '#26334a',
          border: '#2f3c54',
        },
        steel: {
          DEFAULT: '#e4e8ee',
          strong: '#c9d0da',
          line: '#d6dce5',
          bg: '#f3f5f8',
        },
        accent: {
          DEFAULT: '#2f6fb5',
          hover: '#245a96',
        },
        ink: {
          DEFAULT: '#1d2430',
          muted: '#667085',
        },
        status: {
          ok: '#1e8e4e',
          warn: '#b7791f',
          err: '#c53030',
        },
      },
      fontFamily: {
        sans: ['"Segoe UI"', 'system-ui', '-apple-system', 'Arial', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
      },
    },
  },
  plugins: [],
};
