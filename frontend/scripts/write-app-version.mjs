import { execFileSync } from 'node:child_process';
import { readdirSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const frontendRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
const repoRoot = join(frontendRoot, '..');
const outputPath = join(frontendRoot, 'src', 'environments', 'app-version.ts');

function git(args) {
  try {
    return execFileSync('git', ['-C', repoRoot, ...args], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
  } catch {
    return '';
  }
}

function newestMtimeMs(path) {
  const stats = statSync(path);
  if (!stats.isDirectory()) {
    return stats.mtimeMs;
  }
  let newest = stats.mtimeMs;
  for (const entry of readdirSync(path, { withFileTypes: true })) {
    if (
      entry.name === 'app-version.ts' ||
      entry.name === 'app-version.json' ||
      entry.name === 'node_modules' ||
      entry.name === 'dist'
    ) {
      continue;
    }
    newest = Math.max(newest, newestMtimeMs(join(path, entry.name)));
  }
  return newest;
}

function frontendNewestMtimeMs() {
  return Math.max(
    newestMtimeMs(join(frontendRoot, 'src')),
    newestMtimeMs(join(frontendRoot, 'public')),
    newestMtimeMs(join(frontendRoot, 'package.json')),
    newestMtimeMs(join(frontendRoot, 'angular.json')),
  );
}

const shortSha = git(['log', '-1', '--format=%h', '--', 'frontend']) || git(['rev-parse', '--short', 'HEAD']);
const commitTime = git(['log', '-1', '--format=%cI', '--', 'frontend']) || git(['log', '-1', '--format=%cI']);
const dirty = git(['status', '--porcelain', '--', 'frontend']).length > 0;
const newestLocalMs = frontendNewestMtimeMs();
const commitMs = commitTime ? Date.parse(commitTime) : Number.NaN;
const updatedAtMs =
  dirty || !Number.isFinite(commitMs) ? Math.max(newestLocalMs, Number.isFinite(commitMs) ? commitMs : 0) : commitMs;

const payload = {
  version: shortSha ? (dirty ? `${shortSha}-dev` : shortSha) : 'dev',
  updatedAt: new Date(updatedAtMs || Date.now()).toISOString(),
};

writeFileSync(
  outputPath,
  `export const appVersion = ${JSON.stringify(payload, null, 2)} as const;\n`,
);
console.log(`Wrote frontend version ${payload.version} updated ${payload.updatedAt}.`);
