import { writeFileSync } from 'node:fs';

const url = (process.env.NG_DEN_API_BASE_URL ?? '').trim();

if (!url) {
  console.log('NG_DEN_API_BASE_URL is unset; keeping the committed placeholder API base URL.');
  process.exit(0);
}

if (!/^https:\/\/[^\s]+$/.test(url)) {
  console.error('NG_DEN_API_BASE_URL must be an https URL with no whitespace.');
  process.exit(1);
}

writeFileSync(
  'src/environments/environment.ts',
  `export const environment = {\n  apiBaseUrl: ${JSON.stringify(url)},\n};\n`,
);

console.log('Wrote the production API base URL from the build-time variable.');
