import { defineConfig, globalIgnores } from "eslint/config";
import next from "@next/eslint-plugin-next";
import js from "@eslint/js";
import hooks from "eslint-plugin-react-hooks";
import ts from "typescript-eslint";
export default defineConfig([
  globalIgnores([".next/**", "next-env.d.ts", "public/**"]),
  js.configs.recommended,
  ...ts.configs.recommended,
  {
    files: ["**/*.tsx"],
    extends: [next.configs["core-web-vitals"], hooks.configs.flat.recommended],
  },
]);
