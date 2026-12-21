import { defineConfig } from '@playwright/test'

// Exercise the same proxy a customer uses, with the installed Chrome browser.
export default defineConfig({
  testDir: './tests',
  use: {
    baseURL: 'http://127.0.0.1:5173',
    channel: 'chrome',
  },
  workers: 1,
})
