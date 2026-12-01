import type { Config } from 'tailwindcss';

// Tailwind is the layout tool only. The look comes from TACC Core-Styles, so the spacing and colour scales below point
// at Core-Styles' custom properties and nothing else: a class like `gap-md` or `text-accent` always means the TACC
// value. Preflight is off because Core-Styles styles the bare elements itself.
const core = (name: string) => `var(--global-color-${name})`;
const family = (name: string) => ({
  DEFAULT: core(`${name}--normal`),
  light: core(`${name}--light`),
  'x-light': core(`${name}--x-light`),
  dark: core(`${name}--dark`),
  'x-dark': core(`${name}--x-dark`),
  weak: core(`${name}--weak`),
});

const config: Config = {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  corePlugins: { preflight: false },
  theme: {
    spacing: {
      0: '0',
      px: '1px',
      '2xs': 'var(--global-space--xx-small)', // 2px
      xs: 'var(--global-space--x-small)', // 4px
      sm: 'var(--global-space--small)', // 8px
      md: 'var(--global-space--normal)', // 16px
      lg: 'var(--global-space--large)', // 24px
      xl: 'var(--global-space--x-large)', // 48px
    },
    colors: {
      transparent: 'transparent',
      current: 'currentColor',
      white: '#fff',
      neutral: {
        '2x-light': core('primary--xx-light'),
        'x-light': core('primary--x-light'),
        light: core('primary--light'),
        DEFAULT: core('primary--normal'),
        dark: core('primary--dark'),
        'x-dark': core('primary--x-dark'),
        '2x-dark': core('primary--xx-dark'),
      },
      accent: {
        '2x-light': core('accent--xx-light'),
        'x-light': core('accent--x-light'),
        light: core('accent--light'),
        DEFAULT: core('accent--normal'),
        dark: core('accent--dark'),
      },
      success: family('success'),
      warning: family('warning'),
      danger: family('danger'),
      info: family('info'),
      extra: family('extra'),
    },
    extend: {
      fontFamily: { sans: ['var(--global-font-family--sans--portal)'], mono: ['var(--global-font-family--mono)'] },
      maxWidth: { page: '1100px', reading: '72ch' },
      screens: { page: '1100px' },
    },
  },
  plugins: [],
};

export default config;
