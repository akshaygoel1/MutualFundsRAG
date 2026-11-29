/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        ink: '#0b2138',
        brand: '#00b8a9',
        'brand-dark': '#009688',
        surface: '#ffffff',
        canvas: '#f5f8fa',
      },
      borderRadius: {
        card: '14px',
      },
      boxShadow: {
        card: '0 1px 2px rgba(11,33,56,0.06), 0 8px 24px rgba(11,33,56,0.05)',
      },
    },
  },
  plugins: [],
}
