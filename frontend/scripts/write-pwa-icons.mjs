import { spawnSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const script = join(dirname(fileURLToPath(import.meta.url)), 'write-pwa-icons.py');
const commands = process.platform === 'win32' ? ['py', 'python'] : ['python3', 'python'];

for (const command of commands) {
  const result = spawnSync(command, [script], { stdio: 'inherit' });
  if (result.status === 0) {
    process.exit(0);
  }
}

console.error('Could not generate PWA icons from ng-den-logo.jpg. Install Python with Pillow, then rerun.');
process.exit(1);
