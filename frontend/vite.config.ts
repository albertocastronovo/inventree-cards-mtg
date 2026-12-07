import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import { viteExternalsPlugin } from 'vite-plugin-externals';

/**
 * Libraries provided at runtime by the InvenTree frontend (as globals on `window`),
 * so they are not bundled with the plugin. Same list as the official plugin creator.
 */
export const externalLibs: Record<string, string> = {
  react: 'React',
  'react-dom': 'ReactDOM',
  ReactDom: 'ReactDOM',
  '@lingui/core': 'LinguiCore',
  '@lingui/react': 'LinguiReact',
  '@mantine/core': 'MantineCore',
  '@mantine/notifications': 'MantineNotifications'
};

const externalKeys = Object.keys(externalLibs);

/**
 * Build the plugin frontend as ES modules into ../inventree_cards_mtg/static,
 * where InvenTree serves them as /static/plugins/cards-mtg/<name>.js
 */
export default defineConfig({
  plugins: [react({ jsxRuntime: 'classic' }), viteExternalsPlugin(externalLibs)],
  esbuild: {
    jsx: 'preserve'
  },
  build: {
    target: 'esnext',
    cssCodeSplit: false,
    manifest: true,
    sourcemap: true,
    rollupOptions: {
      preserveEntrySignatures: 'exports-only',
      input: ['./src/AddCardsPage.tsx', './src/MoveCardsPage.tsx', './src/LocationPanel.tsx'],
      output: [
        // Un-hashed file names (stable URLs)
        {
          dir: '../inventree_cards_mtg/static',
          entryFileNames: '[name].js',
          assetFileNames: 'assets/[name].[ext]',
          globals: externalLibs
        },
        // Hashed file names, preferred by InvenTree for cache busting
        {
          dir: '../inventree_cards_mtg/static',
          entryFileNames: '[name]-[hash].js',
          assetFileNames: 'assets/[name].[ext]',
          globals: externalLibs
        }
      ],
      external: externalKeys
    }
  },
  optimizeDeps: {
    exclude: externalKeys
  }
});
