// Fails when the built bundle differs from the committed one, or is not
// committed at all (`git diff` alone ignores untracked files).
import { execFileSync } from 'node:child_process';

const DIR = 'custom_components/comfort_optimizer/www/';
const out = execFileSync(
    'git',
    ['status', '--porcelain', '--untracked-files=all', '--', DIR],
    { encoding: 'utf8' }
).trim();
if (out) {
    console.error(`The committed bundle is stale or missing:\n${out}`);
    process.exit(1);
}
