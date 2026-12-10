import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypeScript from "eslint-config-next/typescript";
import jsxA11y from "eslint-plugin-jsx-a11y";

const eslintConfig = [
  ...nextVitals,
  ...nextTypeScript,
  // Accessibility: the full jsx-a11y strict rule set, as errors (next/core-web-vitals enables only a few).
  { files: ["**/*.{jsx,tsx}"], rules: jsxA11y.flatConfigs.strict.rules },
  {
    files: ["src/app/shield/page.tsx"],
    // Restore the tab's sessionStorage key after hydration, when browser storage is available.
    rules: { "react-hooks/set-state-in-effect": "off" },
  },
  {
    ignores: [
      "node_modules/**",
      ".next/**",
      "out/**",
      "build/**",
      "next-env.d.ts",
    ],
  },
];

export default eslintConfig;
