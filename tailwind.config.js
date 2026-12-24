/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: '#0b2239', navy: '#0d2d4e', azure: '#1668b3', aqua: '#00a8a8', mint: '#12805c', danger: '#c1362b', gold: '#e4ad42',
      },
      fontFamily: { sans: ['Inter', 'Segoe UI', 'system-ui', 'sans-serif'], mono: ['JetBrains Mono', 'Consolas', 'monospace'] },
      boxShadow: { card: '0 1px 2px rgba(11,34,57,.05), 0 7px 20px rgba(11,34,57,.05)' },
    },
  },
  plugins: [],
}
