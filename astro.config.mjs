import { defineConfig } from 'astro/config';
const repo = process.env.GITHUB_REPOSITORY?.split('/')[1] || 'radar-tech-diario';
export default defineConfig({ site: 'https://grimag.github.io', base: `/${repo}`, output: 'static' });
