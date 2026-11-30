import { defineConfig } from '@playwright/test'
import { E2E_VITE_URL } from './e2e/isolation'

/**
 * AITP 端到端测试配置。
 * 隔离工装：独立端口后端(默认8762)+临时库+mock 模型(默认18790/18791)+vite(默认5399)，
 * 绝不触碰正式 8760 与 data/aitp.db。global-setup 负责拉起与播种，teardown 负责清理。
 * 串行执行（workers=1）：共享同一个隔离后端，避免并发写库互相干扰。
 */
export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [['list'], ['json', { outputFile: process.env.AITP_E2E_RESULTS_JSON || 'e2e/results.json' }]],
  outputDir: process.env.AITP_E2E_OUTPUT_DIR || 'test-results',
  use: {
    baseURL: E2E_VITE_URL,
    headless: true,
    viewport: { width: 1440, height: 900 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    actionTimeout: 10_000,
    navigationTimeout: 20_000,
  },
  globalSetup: './e2e/global-setup.ts',
  globalTeardown: './e2e/global-teardown.ts',
})
