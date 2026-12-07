/**
 * Development server (live reload) for the plugin frontend.
 *
 * Requires the InvenTree dev server to be configured with:
 *   plugin_dev:
 *     slug: 'cards-mtg'
 *     host: 'http://localhost:5174'
 */
import InventreeHmrPlugin from '@inventreedb/ui/vite';
import { defineConfig } from 'vite';
import { viteExternalsPlugin } from 'vite-plugin-externals';
import viteConfig, { externalLibs } from './vite.config';

export default defineConfig(() => {
  const config: any = {
    ...viteConfig,
    resolve: {},
    server: {
      port: 5174,
      strictPort: true,
      cors: {
        preflightContinue: true,
        origin: '*'
      }
    }
  };

  delete config.esbuild;
  delete config.optimizeDeps;

  config.plugins = [viteExternalsPlugin(externalLibs), InventreeHmrPlugin()];

  return config;
});
