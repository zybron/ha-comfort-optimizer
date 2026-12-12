import { nodeResolve } from '@rollup/plugin-node-resolve';
import terser from '@rollup/plugin-terser';
import typescript from '@rollup/plugin-typescript';

// The output is deterministic (no timestamps, no absolute paths), so that
// `npm run check-bundle` can fail when the committed bundle is stale.
export default {
    input: 'ts/main.ts',
    output: {
        file: 'custom_components/comfort_optimizer/www/comfort-optimizer.js',
        format: 'es'
    },
    plugins: [
        nodeResolve(),
        typescript({ tsconfig: './tsconfig.build.json' }),
        !process.env.ROLLUP_WATCH &&
            terser({ format: { comments: false }, maxWorkers: 1, module: true })
    ],
    watch: { include: 'ts/**' }
};
